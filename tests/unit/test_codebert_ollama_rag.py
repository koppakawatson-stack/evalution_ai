import json
import math
import uuid
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import torch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.common.config import settings
from src.database.session import Base
from src.orchestrator.manifest_generator import generate_manifest
from src.ai_service.chunker import chunk_repository_from_manifest
from src.ai_service.codebert_encoder import CodeBERTEncoder, CODEBERT_DIM
from src.ai_service.embeddings import _pad_or_project_to_1536, EMBEDDING_DIM
from src.ai_service.retriever import index_job_chunks, retrieve_hybrid_evidence
from src.ai_service.llm_client import (
    AIExplanationService,
    CitationValidationError,
    select_model,
)


@pytest.fixture
def rag_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()
    yield db
    db.close()


def test_codebert_mean_pooling_and_1536_projection():
    encoder = CodeBERTEncoder(model_name="microsoft/codebert-base")
    # Simulate loaded HuggingFace tokenizer & CodeBERT transformer output
    mock_tokenizer = MagicMock()
    mock_tokenizer.return_value = {
        "input_ids": torch.tensor([[0, 101, 202, 2]]),
        "attention_mask": torch.tensor([[1, 1, 1, 0]]),
    }
    mock_output = MagicMock()
    mock_output.last_hidden_state = torch.ones((1, 4, CODEBERT_DIM), dtype=torch.float32)
    mock_model = MagicMock(return_value=mock_output)

    encoder._tokenizer = mock_tokenizer
    encoder._model = mock_model
    encoder._load_attempted = True
    encoder._available = True

    vec_768 = encoder.encode("def calculate_discount(price, discount_percent): return price")
    assert vec_768 is not None
    assert len(vec_768) == CODEBERT_DIM
    norm_768 = math.sqrt(sum(v * v for v in vec_768))
    assert abs(norm_768 - 1.0) < 1e-4

    # Fuse into 1536-dim pgvector embedding
    vec_1536 = _pad_or_project_to_1536(vec_768, "def calculate_discount(price, discount_percent)")
    assert len(vec_1536) == EMBEDDING_DIM
    norm_1536 = math.sqrt(sum(v * v for v in vec_1536))
    assert abs(norm_1536 - 1.0) < 1e-4


def test_bm25_rrf_reranker_pipeline_ranks_relevant_code_first(rag_db):
    repo_dir = Path("samples/perfect-repo").resolve()
    manifest = generate_manifest(repo_dir)
    chunks = chunk_repository_from_manifest(repo_dir, manifest["files"])

    job_id = str(uuid.uuid4())
    index_job_chunks(rag_db, job_id, chunks)

    hits = retrieve_hybrid_evidence(rag_db, job_id, "calculate discount percent validation", top_k=3)
    assert len(hits) >= 2
    assert hits[0]["file_path"] == "main.py"
    assert "bm25_score" in hits[0]
    assert "vector_score" in hits[0]
    assert "codebert_rerank_score" in hits[0]


def test_ollama_dual_model_routing_and_structured_json(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    assert select_model(is_uncertain=False, provider="ollama") == settings.OLLAMA_FAST_MODEL
    assert select_model(is_uncertain=True, provider="ollama") == settings.OLLAMA_STRONG_MODEL

    captured_payloads = []

    class FakeResp:
        def __init__(self, status_code, body):
            self.status_code = status_code
            self._body = body

        def json(self):
            return self._body

    class FakeHttpClient:
        def post(self, url, json=None, timeout=30.0):
            captured_payloads.append((url, json))
            return FakeResp(
                200,
                {
                    "message": {
                        "content": json_module.dumps({
                            "criterion": "func-core-implementation",
                            "category": "functionality",
                            "status": "passed",
                            "explanation": "Discount calculation validates range 0..100.",
                            "evidence": "if not (0 <= discount_percent <= 100): raise ValueError",
                            "file_path": "main.py",
                            "line_range": [6, 10],
                            "confidence": "high",
                            "recommended_action": "None required.",
                        })
                    }
                },
            )

    import json as json_module

    service = AIExplanationService(http_client=FakeHttpClient())
    manifest_files = [{"path": "main.py", "size": 250}]
    chunks = [{
        "file_path": "main.py",
        "start_line": 6,
        "end_line": 10,
        "content": "def calculate_discount(price, discount_percent): ...",
    }]

    res_routine = service.explain_criterion(
        criterion="func-core-implementation",
        category="functionality",
        tool_summary="2/2 pytest tests passed",
        retrieved_chunks=chunks,
        manifest_files=manifest_files,
        file_line_counts={"main.py": 15},
        is_uncertain=False,
    )
    assert res_routine["tool_version"] == settings.OLLAMA_FAST_MODEL
    assert captured_payloads[0][0].endswith("/api/chat")
    assert captured_payloads[0][1]["format"] == "json"

    res_uncertain = service.explain_criterion(
        criterion="func-core-implementation",
        category="functionality",
        tool_summary="Edge case unclear",
        retrieved_chunks=chunks,
        manifest_files=manifest_files,
        file_line_counts={"main.py": 15},
        is_uncertain=True,
    )
    assert res_uncertain["tool_version"] == settings.OLLAMA_STRONG_MODEL


def test_ollama_hallucinated_citation_is_rejected(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "message": {
                    "content": json.dumps({
                        "criterion": "sec-check",
                        "category": "security",
                        "status": "failed",
                        "explanation": "Hallucinated file",
                        "evidence": "fake",
                        "file_path": "nonexistent_secret_file.py",
                        "line_range": [1, 3],
                        "confidence": "high",
                        "recommended_action": "None",
                    })
                }
            }

    class FakeClient:
        def post(self, *args, **kwargs):
            return FakeResp()

    service = AIExplanationService(http_client=FakeClient())
    with pytest.raises(CitationValidationError):
        service.explain_criterion(
            criterion="sec-check",
            category="security",
            tool_summary="0 security failures",
            retrieved_chunks=[],
            manifest_files=[{"path": "main.py"}],
        )
