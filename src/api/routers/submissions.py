"""FastAPI router for student repository submissions."""

import os
import threading
import uuid
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.database.session import get_db, engine
from src.database.models import Submission, Job
from src.common.security.auth import get_current_user, CurrentUser
from src.common.utils import parse_uuid
from src.services.submission_service import SubmissionService
from src.orchestrator.pipeline import run_evaluation_job

router = APIRouter(prefix="/submissions", tags=["Submissions"])


class SubmissionRequest(BaseModel):
    task_id: str
    github_url: str
    branch: Optional[str] = "main"
    problem_statement: Optional[str] = Field(default=None, max_length=10000)


class RepositoryDetails(BaseModel):
    owner: str
    name: str
    branch: str
    commit_hash: str
    primary_language: str
    languages: List[str]
    size_kb: int


class ValidationChecks(BaseModel):
    url_valid: bool
    repository_access: bool
    branch_valid: bool
    size_valid: bool
    language_valid: bool


class SubmissionResponse(BaseModel):
    success: bool
    submission_id: str
    job_id: Optional[str] = None
    is_duplicate: Optional[bool] = False
    status: str
    repository: RepositoryDetails
    validation: ValidationChecks


class SubmissionDetailResponse(BaseModel):
    submission_id: str
    task_id: str
    student_id: str
    repository_url: str
    repository_owner: str
    repository_name: str
    branch: str
    commit_hash: str
    problem_statement: Optional[str] = None
    primary_language: Optional[str]
    repository_size_kb: int
    validation_status: str
    submission_status: str
    associated_job_id: Optional[str]
    created_at: str


@router.post("", response_model=SubmissionResponse, status_code=status.HTTP_201_CREATED)
def submit_repository(
    request: SubmissionRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Allows authenticated students to submit their GitHub repository against an assigned task."""
    service = SubmissionService()
    result = service.submit_repository(
        db=db,
        student_id=current_user.user_id,
        task_id=request.task_id,
        github_url=request.github_url,
        branch=request.branch,
        problem_statement=request.problem_statement,
    )
    if (
        not result.get("is_duplicate")
        and result.get("job_id")
        and db.get_bind() == engine
        and os.getenv("DISABLE_BG_WORKER") != "1"
    ):
        threading.Thread(
            target=run_evaluation_job,
            args=(result["job_id"],),
            daemon=True,
        ).start()
    return result


@router.post("/{submission_id}/resubmit", response_model=SubmissionResponse, status_code=status.HTTP_201_CREATED)
def resubmit_repository(
    submission_id: str,
    branch: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Triggers a resubmission check for an existing submission (e.g., after pushing fixes)."""
    sub_uuid = parse_uuid(submission_id, "submission_id")
    sub = db.query(Submission).filter(Submission.id == sub_uuid).first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
    if current_user.role != "admin" and sub.student_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access forbidden")

    service = SubmissionService()
    result = service.submit_repository(
        db=db,
        student_id=sub.student_id,
        task_id=sub.task_id,
        github_url=sub.github_url,
        branch=branch or sub.branch,
        problem_statement=sub.problem_statement,
    )
    if (
        not result.get("is_duplicate")
        and result.get("job_id")
        and db.get_bind() == engine
        and os.getenv("DISABLE_BG_WORKER") != "1"
    ):
        threading.Thread(
            target=run_evaluation_job,
            args=(result["job_id"],),
            daemon=True,
        ).start()
    return result


@router.get("/{submission_id}", response_model=SubmissionDetailResponse)
def get_submission_details(
    submission_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Retrieves submission details.

    Students may only view their own submissions; admins may view all.
    """
    submission_uuid = parse_uuid(submission_id, "submission_id")
    submission = db.query(Submission).filter(Submission.id == submission_uuid).first()
    if not submission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Submission '{submission_id}' not found",
        )

    # Authorization boundary check
    if current_user.role != "admin" and submission.student_id != current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you do not own this submission.",
        )

    # Fetch latest associated job
    latest_job = (
        db.query(Job)
        .filter(Job.submission_id == submission.id)
        .order_by(Job.created_at.desc())
        .first()
    )

    return SubmissionDetailResponse(
        submission_id=str(submission.id),
        task_id=submission.task_id,
        student_id=submission.student_id,
        repository_url=submission.github_url,
        repository_owner=submission.repository_owner or "",
        repository_name=submission.repository_name or "",
        branch=submission.branch,
        commit_hash=submission.commit_hash or "",
        problem_statement=submission.problem_statement,
        primary_language=submission.primary_language,
        repository_size_kb=submission.repository_size_kb,
        validation_status=submission.validation_status,
        submission_status=submission.submission_status,
        associated_job_id=str(latest_job.id) if latest_job else None,
        created_at=submission.created_at.isoformat(),
    )


@router.get("", response_model=List[SubmissionDetailResponse])
def list_student_submissions(
    task_id: Optional[str] = Query(None, description="Filter by task ID"),
    submission_status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Lists submissions for the authenticated student with pagination and filtering."""
    query = db.query(Submission)

    if current_user.role != "admin":
        query = query.filter(Submission.student_id == current_user.user_id)

    if task_id:
        query = query.filter(Submission.task_id == task_id)
    if submission_status:
        query = query.filter(Submission.submission_status == submission_status)

    submissions = (
        query.order_by(Submission.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    results = []
    for sub in submissions:
        latest_job = (
            db.query(Job)
            .filter(Job.submission_id == sub.id)
            .order_by(Job.created_at.desc())
            .first()
        )
        results.append(
            SubmissionDetailResponse(
                submission_id=str(sub.id),
                task_id=sub.task_id,
                student_id=sub.student_id,
                repository_url=sub.github_url,
                repository_owner=sub.repository_owner or "",
                repository_name=sub.repository_name or "",
                branch=sub.branch,
                commit_hash=sub.commit_hash or "",
                problem_statement=sub.problem_statement,
                primary_language=sub.primary_language,
                repository_size_kb=sub.repository_size_kb,
                validation_status=sub.validation_status,
                submission_status=sub.submission_status,
                associated_job_id=str(latest_job.id) if latest_job else None,
                created_at=sub.created_at.isoformat(),
            )
        )
    return results
