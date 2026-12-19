"""Encrypted Evaluation Harness for the AI-Powered GitHub Repository Validation Platform.

Features:
- Authenticated encryption (PBKDF2-HMAC-SHA256 + Fernet AES-128-CBC/HMAC-SHA256)
  for sensitive harness configuration & metadata stored in `harness_config.enc`.
- End-to-end verification runner executing manifest generation, sandbox checks,
  secret redaction, CodeBERT/Ollama RAG retrieval, and 5-area + 12-parameter scoring
  across local `/samples/*` fixtures.

Usage:
    python harness.py encrypt --out harness_config.enc
    python harness.py decrypt --file harness_config.enc
    python harness.py run --file harness_config.enc
"""

import argparse
import base64
import json
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.common.config import settings
from src.common.security.path_validator import is_safe_path, PathSecurityError
from src.database.session import Base
from src.database.models import RubricVersion, Task, Submission, Job
from src.orchestrator.scoring_engine import DEFAULT_WEIGHTS
from src.orchestrator.pipeline import run_evaluation_job

PROJECT_ROOT = Path(__file__).resolve().parent
SAMPLES_ROOT = (PROJECT_ROOT / "samples").resolve()
DEFAULT_DEMO_PASSPHRASE = "evalution-local-demo-passphrase"
KDF_ITERATIONS = 480000


def resolve_in_project(raw_path: str | Path) -> Path:
    """Confines every harness file operation strictly inside PROJECT_ROOT."""
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    resolved = candidate.resolve()
    if not is_safe_path(PROJECT_ROOT, resolved):
        raise PathSecurityError(f"Path '{raw_path}' escapes project root '{PROJECT_ROOT}'.")
    return resolved


def _get_passphrase(cli_passphrase: str | None = None) -> str:
    return cli_passphrase or os.getenv("HARNESS_PASSPHRASE", DEFAULT_DEMO_PASSPHRASE)


def _derive_fernet_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=KDF_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def encrypt_payload(data: Dict[str, Any], passphrase: str) -> Dict[str, Any]:
    """Encrypts a dictionary into a salted PBKDF2 + Fernet envelope."""
    salt = os.urandom(16)
    key = _derive_fernet_key(passphrase, salt)
    token = Fernet(key).encrypt(json.dumps(data, indent=2).encode("utf-8"))
    return {
        "format": "evaluator-harness-v1",
        "cipher": "fernet-aes128-hmac-sha256",
        "kdf": "pbkdf2-hmac-sha256",
        "iterations": KDF_ITERATIONS,
        "salt_b64": base64.b64encode(salt).decode("ascii"),
        "ciphertext": token.decode("ascii"),
    }


def decrypt_payload(envelope: Dict[str, Any], passphrase: str) -> Dict[str, Any]:
    """Decrypts a PBKDF2 + Fernet envelope back to a dictionary."""
    salt = base64.b64decode(envelope["salt_b64"])
    key = _derive_fernet_key(passphrase, salt)
    try:
        plaintext = Fernet(key).decrypt(envelope["ciphertext"].encode("ascii"))
    except InvalidToken as exc:
        raise ValueError("Invalid harness passphrase or corrupted encrypted file.") from exc
    return json.loads(plaintext.decode("utf-8"))


def build_default_harness_info() -> Dict[str, Any]:
    """Constructs the platform metadata & test-harness configuration to store encrypted."""
    return {
        "project_name": settings.PROJECT_NAME,
        "repository_url": "https://github.com/koppakawatson-stack/evalution_ai",
        "rubric_version": "v1.0.0",
        "tech_stack": {
            "frontend": ["React 18", "Tailwind CSS", "Vite"],
            "backend": ["Python 3.12+", "FastAPI", "SQLAlchemy 2.0", "Alembic"],
            "database": ["PostgreSQL 16", "pgvector"],
            "messaging_storage": ["RabbitMQ 3.13 Quorum/DLQ", "MinIO S3"],
            "sandbox": ["Docker (--network none, --read-only, non-root)", "Pytest", "Semgrep", "gVisor runsc"],
            "ai_rag": {
                "code_encoder": settings.CODEBERT_MODEL,
                "ollama_fast_model": settings.OLLAMA_FAST_MODEL,
                "ollama_strong_model": settings.OLLAMA_STRONG_MODEL,
                "ollama_embed_model": settings.OLLAMA_EMBED_MODEL,
                "retrieval": "Dense Vector + BM25 + Reciprocal Rank Fusion + CodeBERT Reranker",
            },
            "observability": ["Prometheus", "Grafana", "k6"],
        },
        "harness_credentials_template": {
            "github_app_id": "CONFIGURE_VIA_ENV_GITHUB_APP_ID",
            "ollama_base_url": settings.OLLAMA_BASE_URL,
            "llm_provider": settings.LLM_PROVIDER,
        },
        "sample_targets": [
            "perfect-repo",
            "half-finished-repo",
            "leaked-secret-repo",
            "broken-wont-run-repo",
            "malicious-repo",
        ],
    }


def write_encrypted_file(out_path: Path, data: Dict[str, Any], passphrase: str) -> None:
    envelope = encrypt_payload(data, passphrase)
    out_path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")


def read_encrypted_file(file_path: Path, passphrase: str) -> Dict[str, Any]:
    envelope = json.loads(file_path.read_text(encoding="utf-8"))
    return decrypt_payload(envelope, passphrase)


def run_harness(config_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Executes end-to-end evaluation against configured sample repos in isolated memory DB."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()

    rubric = RubricVersion(
        id=uuid.uuid4(),
        version_tag=config_data.get("rubric_version", "v1.0.0"),
        title="Harness Rubric",
        weights_json=DEFAULT_WEIGHTS,
        criteria_rules_json={},
    )
    db.add(rubric)
    db.flush()

    task = Task(
        id="harness-task-01",
        title="Encrypted Harness Validation Task",
        description="Automated verification across sample repositories.",
        rubric_version_id=rubric.id,
        allowed_languages=["Python"],
        max_repository_size_kb=102400,
        is_active=True,
    )
    db.add(task)
    db.commit()

    results: List[Dict[str, Any]] = []
    from src.database.models import Report

    for idx, sample_name in enumerate(config_data.get("sample_targets", []), start=1):
        # Strictly confine sample targets to PROJECT_ROOT/samples/
        sample_dir = (SAMPLES_ROOT / sample_name).resolve()
        if sample_dir.parent != SAMPLES_ROOT or not sample_dir.is_dir():
            raise PathSecurityError(f"Sample target '{sample_name}' is outside '{SAMPLES_ROOT}'.")
        commit_hash = f"{idx:040x}"
        sub = Submission(
            student_id=f"harness-student-{idx}",
            task_id="harness-task-01",
            github_url=f"https://github.com/samples/{sample_name}",
            repository_owner="samples",
            repository_name=sample_name,
            branch="main",
            commit_hash=commit_hash,
            primary_language="Python",
            detected_languages=["Python"],
            repository_size_kb=10,
            validation_status="VALIDATED",
            submission_status="PENDING",
        )
        db.add(sub)
        db.flush()

        job = Job(
            submission_id=sub.id,
            commit_hash=commit_hash,
            state="PENDING",
            attempt_count=0,
            max_attempts=3,
        )
        db.add(job)
        db.commit()

        run_evaluation_job(str(job.id), db=db)
        rep = db.query(Report).filter(Report.job_id == job.id).first()
        results.append({
            "sample": sample_name,
            "job_id": str(job.id),
            "score_total": float(rep.score_total) if rep else 0.0,
            "score_band": rep.score_band if rep else "Failed",
            "could_run": bool(rep.could_run) if rep else False,
            "security_hold": bool(rep.has_critical_security_hold) if rep else False,
            "triage_queue": rep.triage_queue if rep else "needs_review",
            "param_count": len(rep.parameter_evaluations_json or []) if rep else 0,
        })

    db.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Encrypted Evaluation Platform Harness")
    parser.add_argument("action", choices=["encrypt", "decrypt", "run"], help="Harness action")
    parser.add_argument("--file", default="harness_config.enc", help="Encrypted file path")
    parser.add_argument("--input", default=None, help="Optional JSON file to encrypt")
    parser.add_argument("--passphrase", default=None, help="Passphrase (defaults to HARNESS_PASSPHRASE env)")
    args = parser.parse_args()

    passphrase = _get_passphrase(args.passphrase)
    target_path = resolve_in_project(args.file)

    if args.action == "encrypt":
        data = (
            json.loads(resolve_in_project(args.input).read_text(encoding="utf-8"))
            if args.input
            else build_default_harness_info()
        )
        write_encrypted_file(target_path, data, passphrase)
        print(f"Encrypted harness configuration written to {target_path}")
    elif args.action == "decrypt":
        data = read_encrypted_file(target_path, passphrase)
        print(json.dumps(data, indent=2))
    elif args.action == "run":
        data = read_encrypted_file(target_path, passphrase)
        summary = run_harness(data)
        print(json.dumps({"project": data["project_name"], "results": summary}, indent=2))


if __name__ == "__main__":
    main()
