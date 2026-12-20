import os
import uuid
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from src.database.session import Base, get_db
from src.database.models import RubricVersion, Task
from src.api.main import app
from src.orchestrator.pipeline import run_evaluation_job
from src.orchestrator.scoring_engine import DEFAULT_WEIGHTS


@pytest.fixture
def e2e_db():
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
        version_tag="v2.0.0-e2e",
        title="E2E Rubric v2.0",
        weights_json=DEFAULT_WEIGHTS,
        criteria_rules_json={},
    )
    db.add(rubric)
    db.flush()

    task = Task(
        id="task-python-intern-01",
        title="Python Internship Task",
        description="Complete Python service",
        rubric_version_id=rubric.id,
        allowed_languages=["Python"],
        max_repository_size_kb=102400,
        is_active=True,
    )
    db.add(task)
    db.commit()
    yield db
    db.close()


@pytest.fixture
def e2e_client(e2e_db):
    def override_get_db():
        try:
            yield e2e_db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    yield client, e2e_db
    app.dependency_overrides.clear()


def test_end_to_end_background_pipeline_report_and_review(e2e_client):
    client, db = e2e_client
    student_headers = {"X-Student-Id": "student-e2e", "X-User-Role": "student"}
    admin_headers = {"X-Student-Id": "reviewer-1", "X-User-Role": "admin"}

    # 1. Submit perfect-repo local sample
    sub_resp = client.post(
        "/api/v1/submissions",
        json={
            "task_id": "task-python-intern-01",
            "github_url": "https://github.com/samples/perfect-repo",
            "branch": "main",
        },
        headers=student_headers,
    )
    assert sub_resp.status_code == 201
    job_id = sub_resp.json()["job_id"]
    submission_id = sub_resp.json()["submission_id"]

    # 2. Execute background pipeline synchronously on test DB
    run_evaluation_job(job_id, db=db)

    # 3. Verify report endpoint uses Rubric v2.0 (10 parameters + 4 Code Quality sub-parameters)
    rep_resp = client.get(f"/api/v1/reports/{job_id}", headers=student_headers)
    assert rep_resp.status_code == 200
    rep = rep_resp.json()
    assert rep["evaluation_version"] == "2.0"
    assert len(rep["parameter_evaluations"]) == 10
    assert len(rep["parameter_evaluations"][2]["sub_parameters"]) == 4
    assert rep["parameter_evaluations"][5]["status"] == "NOT_VERIFIABLE"
    assert rep["certificate_eligible"] is False  # Never granted before human approval
    assert rep["could_run"] is True
    assert len(rep["findings"]) > 0

    # 4. Reviewer checks triage queue (needs_review due to NOT_VERIFIABLE runtime performance)
    q_resp = client.get("/api/v1/reviews/queues?queue=needs_review", headers=admin_headers)
    assert q_resp.status_code == 200
    assert any(item["job_id"] == job_id for item in q_resp.json())

    # 5. Reviewer approval unlocks certificate eligibility
    rev_resp = client.post(
        f"/api/v1/reviews/{job_id}",
        json={"decision": "approved", "reason": "Verified passing tests and clean architecture."},
        headers=admin_headers,
    )
    assert rev_resp.status_code == 201
    assert rev_resp.json()["certificate_eligible"] is True
    assert rev_resp.json()["job_state"] == "Completed"

    # 6. Audit log populated
    audit_resp = client.get(f"/api/v1/reviews/{job_id}/audit", headers=admin_headers)
    assert audit_resp.status_code == 200
    assert len(audit_resp.json()) >= 2

    # 7. Prometheus metrics endpoint responds cleanly
    m_resp = client.get("/metrics")
    assert m_resp.status_code == 200
    assert "evaluation_queue_depth" in m_resp.text

    # 8. Download report endpoints (Markdown & JSON)
    dl_md = client.get(f"/api/v1/reports/{job_id}/download?format=md", headers=student_headers)
    assert dl_md.status_code == 200
    assert "attachment;" in dl_md.headers.get("content-disposition", "")
    assert "# Evaluation Report" in dl_md.text

    dl_json = client.get(f"/api/v1/reports/{job_id}/download?format=json", headers=student_headers)
    assert dl_json.status_code == 200
    assert dl_json.json()["job_id"] == job_id


def test_leaked_secret_repo_triggers_critical_hold_and_redacts(e2e_client):
    client, db = e2e_client
    student_headers = {"X-Student-Id": "student-leak", "X-User-Role": "student"}

    sub_resp = client.post(
        "/api/v1/submissions",
        json={
            "task_id": "task-python-intern-01",
            "github_url": "https://github.com/samples/leaked-secret-repo",
            "branch": "main",
        },
        headers=student_headers,
    )
    assert sub_resp.status_code == 201
    job_id = sub_resp.json()["job_id"]

    run_evaluation_job(job_id, db=db)

    rep_resp = client.get(f"/api/v1/reports/{job_id}", headers=student_headers)
    assert rep_resp.status_code == 200
    rep = rep_resp.json()
    assert rep["has_critical_security_hold"] is True
    assert rep["triage_queue"] == "needs_review"
    # Verify raw secret never appears in report JSON
    assert "AKIAIOSFODNN7EXAMPLE" not in rep_resp.text
    assert "ghp_1234567890" not in rep_resp.text
