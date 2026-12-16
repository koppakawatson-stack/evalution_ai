"""Strong 3-Stage Hybrid RAG Retriever scoped strictly by job_id.

Stage 1A: Dense Vector Similarity (pgvector / CodeBERT / Ollama / fallback)
Stage 1B: BM25 Lexical Scoring (camelCase & snake_case aware)
Stage 2:  Reciprocal Rank Fusion (RRF) combining dense and sparse rankings
Stage 3:  CodeBERT + Path/Symbol Reranker producing final top-K verified chunks
"""

import math
import re
import uuid
from collections import Counter
from typing import List, Dict, Any
from sqlalchemy.orm import Session

from src.common.config import settings
from src.database.models import CodeChunk
from src.common.security.secret_redactor import redact_secrets
from src.ai_service.embeddings import generate_embedding, _tokenize
from src.ai_service.codebert_encoder import codebert_encoder


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _compute_bm25_scores(query_tokens: List[str], docs_tokens: List[List[str]], k1: float = 1.5, b: float = 0.75) -> List[float]:
    """Computes Okapi BM25 scores across all job-scoped code chunks."""
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    avg_dl = sum(len(d) for d in docs_tokens) / max(1, n_docs)
    df: Counter = Counter()
    for d in docs_tokens:
        df.update(set(d))

    unique_q = set(query_tokens)
    scores: List[float] = []
    for d in docs_tokens:
        dl = len(d)
        tf = Counter(d)
        doc_score = 0.0
        for term in unique_q:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            doc_freq = df.get(term, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avg_dl)))
            doc_score += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))
        scores.append(doc_score)
    return scores


def index_job_chunks(
    db: Session,
    job_id: str,
    chunks: List[Dict[str, Any]],
) -> int:
    """Stores secret-redacted chunks and embeddings in code_chunks scoped to job_id."""
    job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id

    # Clear prior chunks for idempotent re-indexing of this job_id
    db.query(CodeChunk).filter(CodeChunk.job_id == job_uuid).delete()

    count = 0
    for ch in chunks:
        safe_content = redact_secrets(ch["content"])
        emb = generate_embedding(f"{ch['file_path']}\n{safe_content}")
        record = CodeChunk(
            job_id=job_uuid,
            file_path=ch["file_path"],
            start_line=ch["start_line"],
            end_line=ch["end_line"],
            chunk_type=ch["chunk_type"],
            content=safe_content,
            embedding=emb,
        )
        db.add(record)
        count += 1

    db.commit()
    return count


def retrieve_hybrid_evidence(
    db: Session,
    job_id: str,
    query: str,
    top_k: int = settings.RAG_TOP_K,
    candidate_k: int = settings.RAG_CANDIDATE_K,
    rrf_k: int = 60,
) -> List[Dict[str, Any]]:
    """3-stage hybrid retrieval (Vector + BM25 -> RRF -> CodeBERT/Structural Reranker)."""
    job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id
    rows = db.query(CodeChunk).filter(CodeChunk.job_id == job_uuid).all()
    if not rows:
        return []

    query_vec = generate_embedding(query)
    query_tokens = _tokenize(query)

    docs_tokens = [_tokenize(f"{r.file_path} {r.content}") for r in rows]
    bm25_scores = _compute_bm25_scores(query_tokens, docs_tokens)

    # Compute dense vector similarity
    vector_scores: List[float] = []
    for row in rows:
        emb = list(row.embedding) if row.embedding is not None else []
        vector_scores.append(max(0.0, _cosine_similarity(query_vec, emb)))

    # Rank indices for Reciprocal Rank Fusion (RRF)
    vec_ranked = sorted(range(len(rows)), key=lambda i: vector_scores[i], reverse=True)
    bm25_ranked = sorted(range(len(rows)), key=lambda i: bm25_scores[i], reverse=True)

    vec_ranks = {idx: rank + 1 for rank, idx in enumerate(vec_ranked)}
    bm25_ranks = {idx: rank + 1 for rank, idx in enumerate(bm25_ranked)}

    candidates: List[Dict[str, Any]] = []
    q_set = set(query_tokens)
    cb_query_vec = codebert_encoder.encode(query) if codebert_encoder.is_available() else None

    for i, row in enumerate(rows):
        rrf_score = (1.0 / (rrf_k + vec_ranks[i])) + (1.0 / (rrf_k + bm25_ranks[i]))
        candidates.append({
            "idx": i,
            "row": row,
            "vector_score": round(vector_scores[i], 4),
            "bm25_score": round(bm25_scores[i], 4),
            "rrf_score": rrf_score,
        })

    # Keep top candidate_k by RRF before Stage-3 reranking
    candidates.sort(key=lambda c: c["rrf_score"], reverse=True)
    shortlist = candidates[:candidate_k]

    reranked: List[Dict[str, Any]] = []
    for item in shortlist:
        row = item["row"]
        safe_content = redact_secrets(row.content)
        path_tokens = set(_tokenize(row.file_path))
        path_boost = 0.15 if (q_set & path_tokens) else 0.0

        # CodeBERT semantic reranking when active, else normalized RRF + vector + BM25
        cb_score = 0.0
        if cb_query_vec is not None:
            cb_doc_vec = codebert_encoder.encode(f"{row.file_path}\n{safe_content}")
            if cb_doc_vec is not None:
                cb_score = max(0.0, codebert_encoder.cosine_similarity(cb_query_vec, cb_doc_vec))

        bm25_norm = item["bm25_score"] / (1.0 + item["bm25_score"])
        final_score = (
            (0.40 * item["vector_score"])
            + (0.30 * bm25_norm)
            + (0.20 * (item["rrf_score"] * 30.0))
            + (0.10 * cb_score)
            + path_boost
        )

        reranked.append({
            "file_path": row.file_path,
            "start_line": row.start_line,
            "end_line": row.end_line,
            "chunk_type": row.chunk_type,
            "content": safe_content,
            "vector_score": item["vector_score"],
            "bm25_score": item["bm25_score"],
            "codebert_rerank_score": round(cb_score, 4),
            "hybrid_score": round(final_score, 4),
        })

    reranked.sort(key=lambda x: x["hybrid_score"], reverse=True)
    return reranked[:top_k]
