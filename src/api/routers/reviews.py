"""Reviewer Dashboard & Certificate Eligibility router (Phase 7).

Provides:
- Triage queues: clear_pass, needs_review, clear_fail, qc_sample
- Human review decisions: approved, override, changes_requested, rejected
- Compulsory reason enforcement & tamper-evident AuditLog recording
- Certificate eligibility gated strictly on approved human review
- Random 20% quality control (QC) re-review sampling
"""

import random
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.database.session import get_db
from src.database.models import Report, Review, Job, Submission, AuditLog
from src.common.security.auth import get_current_user, CurrentUser
from src.orchestrator.scoring_engine import determine_score_band

router = APIRouter(prefix="/reviews", tags=["Reviews"])


def _require_reviewer(user: CurrentUser):
    if user.role not in ("admin", "reviewer"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer or Administrator privileges required.",
        )


class ReviewRequest(BaseModel):
    decision: str = Field(..., pattern="^(approved|override|changes_requested|rejected)$")
    reason: str = Field(..., min_length=5, description="Compulsory justification for review decision")
    score_override: Optional[float] = Field(None, ge=0.0, le=100.0)
    grant_certificate: Optional[bool] = None


class ReviewActionResponse(BaseModel):
    review_id: str
    job_id: str
    reviewer_id: str
    decision: str
    reason: str
    score_override: Optional[float]
    certificate_eligible: bool
    is_qc_sample: bool
    job_state: str
    created_at: str


class TriageQueueItem(BaseModel):
    job_id: str
    submission_id: str
    student_id: str
    task_id: str
    github_url: str
    commit_hash: str
    score_total: float
    score_band: str
    triage_queue: str
    has_critical_security_hold: bool
    plagiarism_flagged: bool
    job_state: str
    certificate_eligible: bool
    is_qc_sample: bool
    created_at: str


class AuditEntryOut(BaseModel):
    id: int
    entity_name: str
    entity_id: str
    actor_id: str
    actor_role: str
    action: str
    changes_json: Optional[Dict[str, Any]]
    created_at: str


@router.get("/queues", response_model=List[TriageQueueItem])
def list_triage_queues(
    queue: Optional[str] = Query(None, description="clear_pass | needs_review | clear_fail | qc_sample"),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Returns evaluated submissions sorted into human reviewer triage queues."""
    _require_reviewer(current_user)

    reports = db.query(Report).order_by(Report.created_at.desc()).all()
    items: List[TriageQueueItem] = []

    for rep in reports:
        job = db.query(Job).filter(Job.id == rep.job_id).first()
        sub = db.query(Submission).filter(Submission.id == job.submission_id).first() if job else None
        if not job or not sub:
            continue

        latest_rev = (
            db.query(Review)
            .filter(Review.job_id == rep.job_id)
            .order_by(Review.created_at.desc())
            .first()
        )
        cert_ok = bool(latest_rev.certificate_eligible) if latest_rev else False
        is_qc = bool(latest_rev.is_qc_sample) if latest_rev else False

        if queue == "qc_sample" and not is_qc:
            continue
        if queue in ("clear_pass", "needs_review", "clear_fail") and rep.triage_queue != queue:
            continue

        plag_flagged = bool((rep.plagiarism_report_json or {}).get("flagged", False))

        items.append(
            TriageQueueItem(
                job_id=str(job.id),
                submission_id=str(sub.id),
                student_id=sub.student_id,
                task_id=sub.task_id,
                github_url=sub.github_url,
                commit_hash=rep.commit_hash,
                score_total=float(rep.score_total),
                score_band=rep.score_band,
                triage_queue=rep.triage_queue,
                has_critical_security_hold=bool(rep.has_critical_security_hold),
                plagiarism_flagged=plag_flagged,
                job_state=job.state,
                certificate_eligible=cert_ok,
                is_qc_sample=is_qc,
                created_at=rep.created_at.isoformat(),
            )
        )
    return items


@router.post("/{job_id}", response_model=ReviewActionResponse, status_code=status.HTTP_201_CREATED)
def submit_human_review(
    job_id: str,
    payload: ReviewRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Submits a human reviewer decision (approve, override with reason, request changes, reject).

    Certificate eligibility is strictly gated on human approval.
    """
    _require_reviewer(current_user)

    job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id
    job = db.query(Job).filter(Job.id == job_uuid).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    report = db.query(Report).filter(Report.job_id == job_uuid).first()
    if not report:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot review job before report exists.")

    if not payload.reason.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Review reason is required.")

    # Certificate eligibility gate: ONLY approved reviews (or explicit approving overrides) grant eligibility
    if payload.decision == "approved":
        certificate_eligible = True
        job.state = "Completed"
    elif payload.decision == "override":
        if payload.score_override is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="score_override is required when decision is 'override'.",
            )
        report.score_total = payload.score_override
        report.score_band = determine_score_band(payload.score_override)
        certificate_eligible = bool(payload.grant_certificate) if payload.grant_certificate is not None else (payload.score_override >= 60.0)
        job.state = "Completed"
    elif payload.decision == "changes_requested":
        certificate_eligible = False
        job.state = "Completed"
    else:  # rejected
        certificate_eligible = False
        job.state = "Completed"

    # Random 20% quality control sampling on approved reviews
    is_qc_sample = (random.random() < 0.20) if payload.decision in ("approved", "override") else False

    review = Review(
        job_id=job_uuid,
        reviewer_id=current_user.user_id,
        decision=payload.decision,
        reason=payload.reason.strip(),
        score_override=payload.score_override,
        certificate_eligible=certificate_eligible,
        is_qc_sample=is_qc_sample,
    )
    db.add(review)
    db.flush()

    db.add(
        AuditLog(
            entity_name="review",
            entity_id=review.id,
            actor_id=current_user.user_id,
            actor_role=current_user.role,
            action=f"review.{payload.decision}",
            changes_json={
                "job_id": str(job_uuid),
                "reason": payload.reason.strip(),
                "score_override": payload.score_override,
                "certificate_eligible": certificate_eligible,
                "is_qc_sample": is_qc_sample,
            },
        )
    )
    db.commit()
    db.refresh(review)

    return ReviewActionResponse(
        review_id=str(review.id),
        job_id=str(job_uuid),
        reviewer_id=review.reviewer_id,
        decision=review.decision,
        reason=review.reason,
        score_override=float(review.score_override) if review.score_override is not None else None,
        certificate_eligible=bool(review.certificate_eligible),
        is_qc_sample=bool(review.is_qc_sample),
        job_state=job.state,
        created_at=review.created_at.isoformat(),
    )


@router.get("/{job_id}/audit", response_model=List[AuditEntryOut])
def get_job_audit_log(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Returns audit trail entries associated with a job, its submission, and its reviews."""
    _require_reviewer(current_user)

    job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id
    job = db.query(Job).filter(Job.id == job_uuid).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    review_ids = [r.id for r in db.query(Review).filter(Review.job_id == job_uuid).all()]
    entity_ids = [job_uuid, job.submission_id] + review_ids

    logs = (
        db.query(AuditLog)
        .filter(AuditLog.entity_id.in_(entity_ids))
        .order_by(AuditLog.created_at.asc())
        .all()
    )
    return [
        AuditEntryOut(
            id=entry.id,
            entity_name=entry.entity_name,
            entity_id=str(entry.entity_id),
            actor_id=entry.actor_id,
            actor_role=entry.actor_role,
            action=entry.action,
            changes_json=entry.changes_json,
            created_at=entry.created_at.isoformat(),
        )
        for entry in logs
    ]
