import uuid
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi import HTTPException

from src.database.session import Base
from src.database.models import Task, RubricVersion, Submission, Job, OutboxEvent
from src.services.submission_service import SubmissionService
from src.services.github_app import GitHubAppService
from tests.unit.test_github_validation import MockHTTPClient, MockHTTPResponse


@pytest.fixture
def in_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSessionLocal()

    # Seed rubric and task
    rubric = RubricVersion(
        id=uuid.uuid4(),
        version_tag="v1.0.0-test",
        title="Test Rubric",
        weights_json={"functionality": 0.2},
        criteria_rules_json={},
    )
    db.add(rubric)
    db.flush()

    task = Task(
        id="task-python-01",
        title="Python Task",
        description="Write a clean Python microservice",
        rubric_version_id=rubric.id,
        allowed_languages=["Python"],
        max_repository_size_kb=50000,
        is_active=True,
    )
    db.add(task)
    db.commit()

    yield db
    db.close()


@pytest.fixture
def mock_github_service():
    client = MockHTTPClient({
        "/repos/octocat/Project/branches/main": MockHTTPResponse(
            200, {"commit": {"sha": "1111222233334444555566667777888899990000"}}
        ),
        "/repos/octocat/Project/branches/feature": MockHTTPResponse(
            200, {"commit": {"sha": "aaaabbbbccccddddeeeeffff0000111122223333"}}
        ),
        "/repos/octocat/Project/languages": MockHTTPResponse(200, {"Python": 1000}),
        "/repos/octocat/Project": MockHTTPResponse(
            200, {"size": 1024, "default_branch": "main", "language": "Python"}
        ),
    })
    return GitHubAppService(client=client)


def test_submission_success(in_memory_db, mock_github_service):
    service = SubmissionService(github_service=mock_github_service)
    result = service.submit_repository(
        db=in_memory_db,
        student_id="student-123",
        task_id="task-python-01",
        github_url="https://github.com/octocat/Project",
        branch="main",
    )

    assert result["success"] is True
    assert result["is_duplicate"] is False
    assert result["repository"]["commit_hash"] == "1111222233334444555566667777888899990000"

    # Verify Database records
    sub = in_memory_db.query(Submission).filter(Submission.student_id == "student-123").first()
    assert sub is not None
    assert sub.repository_owner == "octocat"
    assert sub.repository_name == "Project"

    job = in_memory_db.query(Job).filter(Job.submission_id == sub.id).first()
    assert job is not None
    assert job.commit_hash == "1111222233334444555566667777888899990000"
    assert job.state == "PENDING"

    # Verify Outbox event
    outbox = in_memory_db.query(OutboxEvent).filter(OutboxEvent.status == "PENDING").first()
    assert outbox is not None
    assert outbox.payload["job_id"] == str(job.id)
    assert outbox.payload["commit_hash"] == job.commit_hash


def test_idempotent_duplicate_submission(in_memory_db, mock_github_service):
    service = SubmissionService(github_service=mock_github_service)

    # First submission
    res1 = service.submit_repository(
        db=in_memory_db,
        student_id="student-123",
        task_id="task-python-01",
        github_url="https://github.com/octocat/Project",
        branch="main",
    )
    assert res1["is_duplicate"] is False

    # Second submission with exact same commit
    res2 = service.submit_repository(
        db=in_memory_db,
        student_id="student-123",
        task_id="task-python-01",
        github_url="https://github.com/octocat/Project",
        branch="main",
    )
    assert res2["is_duplicate"] is True
    assert res2["submission_id"] == res1["submission_id"]
    assert res2["job_id"] == res1["job_id"]

    # Verify only ONE job was created
    job_count = in_memory_db.query(Job).count()
    assert job_count == 1


def test_resubmission_with_different_commit(in_memory_db, mock_github_service):
    service = SubmissionService(github_service=mock_github_service)

    # Submit main branch
    res1 = service.submit_repository(
        db=in_memory_db,
        student_id="student-123",
        task_id="task-python-01",
        github_url="https://github.com/octocat/Project",
        branch="main",
    )

    # Submit feature branch with different commit
    res2 = service.submit_repository(
        db=in_memory_db,
        student_id="student-123",
        task_id="task-python-01",
        github_url="https://github.com/octocat/Project",
        branch="feature",
    )

    assert res2["is_duplicate"] is False
    assert res2["submission_id"] == res1["submission_id"]
    assert res2["job_id"] != res1["job_id"]

    # Two distinct jobs exist for the single submission
    jobs = in_memory_db.query(Job).all()
    assert len(jobs) == 2


def test_missing_task_rejected(in_memory_db, mock_github_service):
    service = SubmissionService(github_service=mock_github_service)
    with pytest.raises(HTTPException) as exc_info:
        service.submit_repository(
            db=in_memory_db,
            student_id="student-123",
            task_id="non-existent-task",
            github_url="https://github.com/octocat/Project",
        )
    assert exc_info.value.status_code == 404

