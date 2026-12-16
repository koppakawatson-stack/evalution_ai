"""Multi-tier Embedding Generator for Strong Hybrid RAG.

Priority order:
1. CodeBERT (microsoft/codebert-base) 768-dim semantic vector fused with 768-dim identifier hash -> 1536-dim
2. Ollama local embedding endpoint (/api/embeddings, e.g. nomic-embed-text) -> 1536-dim
3. Hosted OpenAI-compatible embedding API -> 1536-dim
4. Deterministic 1536-dim sparse feature-hashed fallback (offline/CI safe)
"""

import hashlib
import math
import os
import re
from typing import List, Optional
import httpx

from src.common.config import settings
from src.ai_service.codebert_encoder import codebert_encoder, CODEBERT_DIM

EMBEDDING_DIM = 1536


def _tokenize(text: str) -> List[str]:
    # Split camelCase & snake_case identifiers for stronger code lexical matching
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return re.findall(r"[a-zA-Z0-9_]{2,}", expanded.lower())


def _normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        return [v / norm for v in vec]
    return vec


def generate_local_embedding(text: str, dim: int = EMBEDDING_DIM) -> List[float]:
    """Deterministic normalized feature-hashed vector suitable for cosine similarity."""
    vec = [0.0] * dim
    tokens = _tokenize(text)
    if not tokens:
        return vec

    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign

    return _normalize(vec)


def _pad_or_project_to_1536(vec: List[float], text: str) -> List[float]:
    """Combines dense model embeddings (e.g., 768-dim CodeBERT) with lexical tail into 1536 dims."""
    if len(vec) == EMBEDDING_DIM:
        return _normalize(vec)
    if len(vec) < EMBEDDING_DIM:
        tail_dim = EMBEDDING_DIM - len(vec)
        tail = generate_local_embedding(text, dim=tail_dim)
        # Weight dense semantic part higher (0.75) than lexical tail (0.25)
        dense_scaled = [v * 0.75 for v in _normalize(vec)]
        tail_scaled = [v * 0.25 for v in tail]
        return _normalize(dense_scaled + tail_scaled)
    return _normalize(vec[:EMBEDDING_DIM])


def _try_ollama_embedding(text: str) -> Optional[List[float]]:
    if os.getenv("EMBEDDING_PROVIDER", "auto") not in ("ollama", "auto"):
        return None
    from src.ai_service.llm_client import is_ollama_available
    if not is_ollama_available(settings.OLLAMA_BASE_URL):
        return None
    try:
        resp = httpx.post(
            f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/embeddings",
            json={"model": settings.OLLAMA_EMBED_MODEL, "prompt": text[:4000]},
            timeout=1.5,
        )
        if resp.status_code == 200:
            emb = resp.json().get("embedding")
            if isinstance(emb, list) and len(emb) > 0:
                return _pad_or_project_to_1536(emb, text)
    except Exception:
        return None
    return None


def generate_embedding(text: str) -> List[float]:
    """Generates a 1536-dim embedding using CodeBERT, Ollama, OpenAI, or deterministic fallback."""
    # 1. CodeBERT (local deep code representation)
    cb_vec = codebert_encoder.encode(text)
    if cb_vec is not None and len(cb_vec) == CODEBERT_DIM:
        return _pad_or_project_to_1536(cb_vec, text)

    # 2. Ollama local embedding model (if running locally)
    ollama_vec = _try_ollama_embedding(text)
    if ollama_vec is not None:
        return ollama_vec

    # 3. Hosted OpenAI-compatible embedding endpoint
    api_key = os.getenv("OPENAI_API_KEY", "")
    embed_url = os.getenv("EMBEDDING_API_URL", "")
    if api_key and embed_url:
        try:
            resp = httpx.post(
                embed_url,
                headers={"Authorization": f"Bearer {api_key}"},
                json={"input": text[:8000], "model": os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")},
                timeout=10.0,
            )
            if resp.status_code == 200:
                data = resp.json()["data"][0]["embedding"]
                return _pad_or_project_to_1536(data, text)
        except Exception:
            pass

    # 4. Deterministic offline fallback
    return generate_local_embedding(text)
