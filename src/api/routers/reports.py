"""Reports API router (Phase 6): score breakdown, evidence, reproducibility, and certificate status."""

import json
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.database.session import get_db
from src.database.models import Report, Finding, Job, Submission, RubricVersion, Review
from src.common.security.auth import get_current_user, CurrentUser
from src.common.utils import parse_uuid

router = APIRouter(prefix="/reports", tags=["Reports"])


class FindingOut(BaseModel):
    id: str
    category: str
    criterion: str
    status: str
    explanation: str
    evidence: str
    file_path: Optional[str]
    line_range: Optional[List[int]]
    confidence: str
    recommended_action: Optional[str]
    tool: str
    tool_version: str


class ReviewSummaryOut(BaseModel):
    reviewer_id: str
    decision: str
    reason: str
    score_override: Optional[float]
    certificate_eligible: bool
    is_qc_sample: bool
    created_at: str


class ReportDetailResponse(BaseModel):
    report_id: str
    job_id: str
    submission_id: str
    task_id: str
    github_url: str
    branch: str
    commit_hash: str
    rubric_version: str
    evaluation_version: str = "2.0"
    tool_versions: Dict[str, Any]
    job_state: str
    score_total: float
    category_scores: Dict[str, float]
    score_band: str
    has_critical_security_hold: bool
    triage_queue: str
    could_run: bool
    could_not_run_reason: Optional[str]
    summary: str
    plagiarism_report: Optional[Dict[str, Any]]
    parameter_evaluations: Optional[List[Dict[str, Any]]] = None
    final_report: Optional[Dict[str, Any]] = None
    certificate_eligible: bool
    latest_review: Optional[ReviewSummaryOut]
    findings: List[FindingOut]
    created_at: str


@router.get("/{job_id}", response_model=ReportDetailResponse)
def get_job_report(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Returns full evidence-based evaluation report for a job."""
    job_uuid = parse_uuid(job_id, "job_id")
    job = db.query(Job).filter(Job.id == job_uuid).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    sub = db.query(Submission).filter(Submission.id == job.submission_id).first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")

    if current_user.role not in ("admin", "reviewer") and sub.student_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access forbidden")

    report = db.query(Report).filter(Report.job_id == job_uuid).first()
    if not report:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Report not ready yet; current job state is '{job.state}'.",
        )

    rubric = db.query(RubricVersion).filter(RubricVersion.id == report.rubric_version_id).first()
    findings_rows = db.query(Finding).filter(Finding.job_id == job_uuid).all()
    latest_rev = (
        db.query(Review)
        .filter(Review.job_id == job_uuid)
        .order_by(Review.created_at.desc())
        .first()
    )

    findings_out = [
        FindingOut(
            id=str(f.id),
            category=f.category,
            criterion=f.criterion,
            status=f.status,
            explanation=f.explanation,
            evidence=f.evidence,
            file_path=f.file_path,
            line_range=[f.start_line, f.end_line] if f.start_line and f.end_line else None,
            confidence=f.confidence,
            recommended_action=f.recommended_action,
            tool=f.tool,
            tool_version=f.tool_version,
        )
        for f in findings_rows
    ]

    rev_out = None
    certificate_eligible = False
    if latest_rev:
        certificate_eligible = bool(latest_rev.certificate_eligible)
        rev_out = ReviewSummaryOut(
            reviewer_id=latest_rev.reviewer_id,
            decision=latest_rev.decision,
            reason=latest_rev.reason,
            score_override=float(latest_rev.score_override) if latest_rev.score_override is not None else None,
            certificate_eligible=bool(latest_rev.certificate_eligible),
            is_qc_sample=bool(latest_rev.is_qc_sample),
            created_at=latest_rev.created_at.isoformat(),
        )

    eval_version = (
        str((report.final_report_json or {}).get("evaluation_version"))
        if (report.final_report_json and "evaluation_version" in report.final_report_json)
        else ("1.0" if (rubric and rubric.version_tag.startswith("v1")) else "2.0")
    )

    return ReportDetailResponse(
        report_id=str(report.id),
        job_id=str(job.id),
        submission_id=str(sub.id),
        task_id=sub.task_id,
        github_url=sub.github_url,
        branch=sub.branch,
        commit_hash=report.commit_hash,
        rubric_version=rubric.version_tag if rubric else "v2.0.0",
        evaluation_version=eval_version,
        tool_versions=report.tool_versions_json or {},
        job_state=job.state,
        score_total=float(report.score_total),
        category_scores=report.category_scores_json or {},
        score_band=report.score_band,
        has_critical_security_hold=bool(report.has_critical_security_hold),
        triage_queue=report.triage_queue,
        could_run=bool(report.could_run),
        could_not_run_reason=report.could_not_run_reason,
        summary=report.summary,
        plagiarism_report=report.plagiarism_report_json,
        parameter_evaluations=report.parameter_evaluations_json,
        final_report=report.final_report_json,
        certificate_eligible=certificate_eligible,
        latest_review=rev_out,
        findings=findings_out,
        created_at=report.created_at.isoformat(),
    )


def _format_markdown_report(rep: ReportDetailResponse) -> str:
    lines = [
        f"# Evaluation Report — {rep.github_url}",
        "",
        f"- **Job ID:** `{rep.job_id}`",
        f"- **Submission ID:** `{rep.submission_id}`",
        f"- **Task ID:** `{rep.task_id}`",
        f"- **Branch / Commit:** `{rep.branch}` @ `{rep.commit_hash}`",
        f"- **Rubric Version:** `{rep.rubric_version}` (Evaluation v{rep.evaluation_version})",
        f"- **Overall Score:** **{rep.score_total:.2f} / 100** ({rep.score_band})",
        f"- **Certificate Eligible:** {'Yes' if rep.certificate_eligible else 'Pending Human Approval'}",
        f"- **Critical Security Hold:** {'YES' if rep.has_critical_security_hold else 'No'}",
        "",
        "## Category Breakdown",
    ]
    for cat, val in rep.category_scores.items():
        lines.append(f"- **{cat}:** {float(val):.2f} / 100")

    if rep.parameter_evaluations:
        heading = "## 10-Parameter Evaluation (Rubric v2.0)" if rep.evaluation_version == "2.0" else "## 12-Parameter Evaluation (Historical v1.0)"
        lines.extend(["", heading])
        for p in rep.parameter_evaluations:
            if "name" in p:
                # Rubric v2.0 parameter structure
                lines.append(
                    f"- **{p['id']}. {p['name']}** — {p['status']} ({p['score']}/{p['max_score']}) | Confidence: {p['confidence']}"
                )
                for sub in p.get("sub_parameters") or []:
                    lines.append(
                        f"  - **{sub['id']} {sub['name']}** — {sub['status']} ({sub['score']}/{sub['max_score']}) | Confidence: {sub['confidence']}"
                    )
            else:
                # Historical v1.0 parameter structure
                lines.append(
                    f"- **{p['parameter_name']}** — {p['evaluation_status']} ({p['marks_awarded']}/{p['max_marks']}): {p['explanation']}"
                )

    lines.extend(["", f"## Evidence-Based Findings ({len(rep.findings)})"])
    for f in rep.findings:
        loc = f"{f.file_path or 'repo-wide'}" + (f" L{f.line_range[0]}-{f.line_range[1]}" if f.line_range else "")
        lines.extend([
            f"### [{f.status.upper()}] {f.criterion} ({f.category})",
            f"- **Tool:** `{f.tool}@{f.tool_version}` | **Location:** `{loc}` | **Confidence:** `{f.confidence}`",
            f"- **Explanation:** {f.explanation}",
            f"- **Evidence:** `{f.evidence.replace(chr(10), ' ')}`",
            f"- **Recommended Action:** {f.recommended_action or 'None'}",
            "",
        ])

    if rep.final_report and rep.final_report.get("13_final_recommendation"):
        lines.extend(["## Final Recommendation", rep.final_report["13_final_recommendation"]])
    return "\n".join(lines)


@router.get("/{job_id}/download")
def download_job_report(
    job_id: str,
    format: str = Query("md", pattern="^(md|json)$"),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Downloads the evaluation report as a Markdown (.md) or JSON (.json) attachment."""
    rep = get_job_report(job_id=job_id, db=db, current_user=current_user)
    short_id = rep.job_id[:8]
    if format == "json":
        content = json.dumps(rep.model_dump(), indent=2)
        return Response(
            content=content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="evaluation-report-{short_id}.json"'},
        )
    md_content = _format_markdown_report(rep)
    return Response(
        content=md_content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="evaluation-report-{short_id}.md"'},
    )
