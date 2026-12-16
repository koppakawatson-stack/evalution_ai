import uuid
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from src.database.session import Base, get_db
from src.database.models import Task, RubricVersion, Submission, Job
from src.api.main import app
from src.services.github_app import GitHubAppService
from src.services.submission_service import SubmissionService
import src.api.routers.submissions as sub_router
from tests.unit.test_github_validation import MockHTTPClient, MockHTTPResponse


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()

    # Seed
    rubric = RubricVersion(
        id=uuid.uuid4(),
        version_tag="v1.0.0-fullstack",
        title="Fullstack Evaluation Rubric",
        weights_json={"functionality": 0.2},
        criteria_rules_json={},
    )
    db.add(rubric)
    db.flush()

    task = Task(
        id="task-react-python",
        title="React + Python Project",
        description="Fullstack internship task",
        rubric_version_id=rubric.id,
        allowed_languages=["Python", "JavaScript", "TypeScript"],
        max_repository_size_kb=102400,
        is_active=True,
    )
    db.add(task)
    db.commit()

    yield db
    db.close()


@pytest.fixture
def client(test_db):
    def override_get_db():
        try:
            yield test_db
        finally:
            pass

    # Mock GitHub Service in submission router
    mock_gh_client = MockHTTPClient({
        "/repos/student-org/intern-submission/branches/main": MockHTTPResponse(
            200, {"commit": {"sha": "9999888877776666555544443333222211110000"}}
        ),
        "/repos/student-org/intern-submission/languages": MockHTTPResponse(
            200, {"Python": 5000, "TypeScript": 3000}
        ),
        "/repos/student-org/intern-submission": MockHTTPResponse(
            200, {"size": 4096, "default_branch": "main", "language": "Python"}
        ),
    })
    mock_service = GitHubAppService(client=mock_gh_client)

    # Monkeypatch SubmissionService in router
    orig_service_init = sub_router.SubmissionService
    sub_router.SubmissionService = lambda: SubmissionService(github_service=mock_service)

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()
    sub_router.SubmissionService = orig_service_init


def test_full_submission_flow_and_job_tracking(client):
    headers = {
        "X-Student-Id": "student-alice",
        "X-User-Role": "student",
    }

    # 1. Post Submission
    post_resp = client.post(
        "/api/v1/submissions",
        json={
            "task_id": "task-react-python",
            "github_url": "https://github.com/student-org/intern-submission",
            "branch": "main",
        },
        headers=headers,
    )
    assert post_resp.status_code == 201
    post_data = post_resp.json()
    assert post_data["success"] is True
    assert post_data["status"] == "VALIDATED"
    submission_id = post_data["submission_id"]
    job_id = post_data["job_id"]

    # 2. Get Submission Details as owner
    get_sub_resp = client.get(
        f"/api/v1/submissions/{submission_id}",
        headers=headers,
    )
    assert get_sub_resp.status_code == 200
    sub_details = get_sub_resp.json()
    assert sub_details["student_id"] == "student-alice"
    assert sub_details["associated_job_id"] == job_id

    # 3. Get Job Status as owner
    job_resp = client.get(
        f"/api/v1/jobs/{job_id}",
        headers=headers,
    )
    assert job_resp.status_code == 200
    job_data = job_resp.json()
    assert job_data["status"] == "PENDING"
    assert job_data["commit_hash"] == "9999888877776666555544443333222211110000"

    # 4. Access as unauthorized student rejected
    unauthorized_headers = {
        "X-Student-Id": "student-bob",
        "X-User-Role": "student",
    }
    forbidden_resp = client.get(
        f"/api/v1/submissions/{submission_id}",
        headers=unauthorized_headers,
    )
    assert forbidden_resp.status_code == 403

    # 5. Admin access permitted
    admin_headers = {
        "X-Student-Id": "admin-1",
        "X-User-Role": "admin",
    }
    admin_resp = client.get(
        f"/api/v1/submissions/{submission_id}",
        headers=admin_headers,
    )
    assert admin_resp.status_code == 200

    # 6. Admin list jobs
    admin_jobs_resp = client.get(
        "/api/v1/admin/jobs",
        headers=admin_headers,
    )
    assert admin_jobs_resp.status_code == 200
    assert len(admin_jobs_resp.json()) >= 1

