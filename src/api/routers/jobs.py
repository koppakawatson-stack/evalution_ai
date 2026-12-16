"""FastAPI router for job tracking and administrative evaluation monitoring."""

import uuid
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.database.session import get_db
from src.database.models import Job, Submission
from src.common.security.auth import get_current_user, require_admin, CurrentUser
from src.common.utils import parse_uuid

router = APIRouter(tags=["Jobs"])


class JobStatusResponse(BaseModel):
    job_id: str
    submission_id: str
    commit_hash: str
    status: str
    attempt_count: int
    max_attempts: int
    queued_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error_message: Optional[str] = None


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_job_status(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Retrieves execution status for an evaluation job.

    Students may only check jobs associated with their own submissions.
    """
    job_uuid = parse_uuid(job_id, "job_id")
    job = db.query(Job).filter(Job.id == job_uuid).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Evaluation job '{job_id}' not found",
        )

    # Authorization boundary check
    submission = db.query(Submission).filter(Submission.id == job.submission_id).first()
    if not submission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Parent submission not found",
        )

    if current_user.role != "admin" and submission.student_id != current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: you do not own the submission linked to this job.",
        )

    return JobStatusResponse(
        job_id=str(job.id),
        submission_id=str(job.submission_id),
        commit_hash=job.commit_hash,
        status=job.state,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        queued_at=job.queued_at.isoformat() if job.queued_at else None,
        started_at=job.started_at.isoformat() if job.started_at else None,
        completed_at=job.completed_at.isoformat() if job.completed_at else None,
        error_message=job.error_message,
    )


@router.get("/admin/jobs", response_model=List[JobStatusResponse])
def admin_list_jobs(
    job_status: Optional[str] = Query(None, description="Filter by job status (PENDING, QUEUED, etc.)"),
    student_id: Optional[str] = Query(None, description="Filter by student ID"),
    task_id: Optional[str] = Query(None, description="Filter by task ID"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Admin-only endpoint for monitoring all evaluation jobs across the platform."""
    require_admin(current_user)

    query = db.query(Job).join(Submission, Job.submission_id == Submission.id)

    if job_status:
        query = query.filter(Job.state == job_status)
    if student_id:
        query = query.filter(Submission.student_id == student_id)
    if task_id:
        query = query.filter(Submission.task_id == task_id)

    jobs = query.order_by(Job.created_at.desc()).offset(offset).limit(limit).all()

    return [
        JobStatusResponse(
            job_id=str(j.id),
            submission_id=str(j.submission_id),
            commit_hash=j.commit_hash,
            status=j.state,
            attempt_count=j.attempt_count,
            max_attempts=j.max_attempts,
            queued_at=j.queued_at.isoformat() if j.queued_at else None,
            started_at=j.started_at.isoformat() if j.started_at else None,
            completed_at=j.completed_at.isoformat() if j.completed_at else None,
            error_message=j.error_message,
        )
        for j in jobs
    ]
