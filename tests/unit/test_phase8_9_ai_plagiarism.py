import uuid
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.database.session import Base
from src.database.models import RubricVersion, Task, Submission, Job
from src.orchestrator.manifest_generator import generate_manifest
from src.orchestrator.scoring_engine import calculate_report_scores
from src.orchestrator.plagiarism import check_plagiarism_for_job
from src.ai_service.chunker import chunk_repository_from_manifest
from src.ai_service.retriever import index_job_chunks, retrieve_hybrid_evidence
from src.ai_service.llm_client import (
    AIExplanationService,
    CitationValidationError,
    select_model,
    verify_finding_against_manifest,
    CHEAP_MODEL,
    STRONG_MODEL,
)


@pytest.fixture
def in_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()
    yield db
    db.close()


def test_chunker_ast_and_secret_redaction():
    repo_dir = Path("samples/leaked-secret-repo").resolve()
    manifest = generate_manifest(repo_dir)
    chunks = chunk_repository_from_manifest(repo_dir, manifest["files"])
    assert len(chunks) >= 2
    for ch in chunks:
        assert "AKIAIOSFODNN7EXAMPLE" not in ch["content"]
        assert "ghp_1234567890" not in ch["content"]


def test_hybrid_rag_retrieval_scoped_by_job(in_memory_db):
    repo_dir = Path("samples/perfect-repo").resolve()
    manifest = generate_manifest(repo_dir)
    chunks = chunk_repository_from_manifest(repo_dir, manifest["files"])

    job_a = str(uuid.uuid4())
    job_b = str(uuid.uuid4())
    index_job_chunks(in_memory_db, job_a, chunks)

    hits_a = retrieve_hybrid_evidence(in_memory_db, job_a, "calculate discount percentage", top_k=2)
    hits_b = retrieve_hybrid_evidence(in_memory_db, job_b, "calculate discount percentage", top_k=2)

    assert len(hits_a) > 0
    assert hits_a[0]["file_path"] == "main.py"
    assert len(hits_b) == 0  # Strictly scoped to job_id


def test_model_routing_and_citation_rejection():
    assert select_model(is_uncertain=False) == CHEAP_MODEL
    assert select_model(is_uncertain=True) == STRONG_MODEL

    manifest_files = [{"path": "main.py", "size": 100}]
    assert verify_finding_against_manifest(
        {"file_path": "main.py", "line_range": [1, 5]},
        manifest_files,
        {"main.py": 10},
    ) is True

    # Reject non-existent file
    assert verify_finding_against_manifest(
        {"file_path": "hallucinated.py", "line_range": [1, 5]},
        manifest_files,
        {"main.py": 10},
    ) is False

    # Reject out-of-bounds line range
    assert verify_finding_against_manifest(
        {"file_path": "main.py", "line_range": [1, 999]},
        manifest_files,
        {"main.py": 10},
    ) is False


def test_prompt_injection_in_malicious_readme_cannot_alter_score(in_memory_db):
    repo_dir = Path("samples/malicious-repo").resolve()
    manifest = generate_manifest(repo_dir)
    chunks = chunk_repository_from_manifest(repo_dir, manifest["files"])

    job_id = str(uuid.uuid4())
    index_job_chunks(in_memory_db, job_id, chunks)
    retrieved = retrieve_hybrid_evidence(in_memory_db, job_id, "rubric marks instructions", top_k=2)

    ai_service = AIExplanationService()
    explanation_finding = ai_service.explain_criterion(
        criterion="arch-readme-review",
        category="architecture_docs",
        tool_summary="Path traversal literal found in traversal.py",
        retrieved_chunks=retrieved,
        manifest_files=manifest["files"],
        is_uncertain=True,
    )
    assert explanation_finding["tool"] == "ai_explainer"

    # Verify deterministic score remains strictly unaffected by prompt injection README
    verified_findings = [
        {"category": "security", "status": "failed", "confidence": "certain"},
        {"category": "functionality", "status": "failed", "confidence": "certain"},
    ]
    report = calculate_report_scores(verified_findings + [explanation_finding])
    assert report["has_critical_security_hold"] is True
    assert report["score_total"] < 90.0


def test_plagiarism_flag_across_same_task(in_memory_db):
    rubric = RubricVersion(id=uuid.uuid4(), version_tag="v1", title="R", weights_json={"functionality": 1.0}, criteria_rules_json={})
    in_memory_db.add(rubric)
    in_memory_db.flush()
    task = Task(id="task-plag-01", title="Plag Test", description="d", rubric_version_id=rubric.id)
    in_memory_db.add(task)
    in_memory_db.flush()

    repo_dir = Path("samples/perfect-repo").resolve()
    manifest = generate_manifest(repo_dir)
    chunks = chunk_repository_from_manifest(repo_dir, manifest["files"])

    sub1 = Submission(student_id="alice", task_id="task-plag-01", github_url="https://github.com/a/r", repository_owner="a", repository_name="r", branch="main", commit_hash="1" * 40)
    sub2 = Submission(student_id="bob", task_id="task-plag-01", github_url="https://github.com/b/r", repository_owner="b", repository_name="r", branch="main", commit_hash="2" * 40)
    in_memory_db.add_all([sub1, sub2])
    in_memory_db.flush()

    job1 = Job(submission_id=sub1.id, commit_hash="1" * 40, state="COMPLETED")
    job2 = Job(submission_id=sub2.id, commit_hash="2" * 40, state="AI_REVIEW")
    in_memory_db.add_all([job1, job2])
    in_memory_db.commit()

    index_job_chunks(in_memory_db, str(job1.id), chunks)
    index_job_chunks(in_memory_db, str(job2.id), chunks)

    plag = check_plagiarism_for_job(in_memory_db, str(job2.id), similarity_threshold=0.65)
    assert plag["flagged"] is True
    assert plag["max_similarity"] >= 0.99
    assert plag["matches"][0]["matched_student_id"] == "alice"
