"""End-to-end background evaluation pipeline (Phases 3, 4, 5, 8, 9, 10).

Executes asynchronously in the background via FastAPI BackgroundTasks or RabbitMQ Worker:
Submitted -> Queued -> Running -> AI Review -> Awaiting Review -> Completed / Failed
"""

import logging
import shutil
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from src.database.session import SessionLocal
from src.database.models import (
    Submission,
    Job,
    Task,
    RubricVersion,
    Manifest,
    Finding,
    Report,
    AuditLog,
)
from src.orchestrator.repo_fetcher import RepoFetcher
from src.orchestrator.sandbox_driver import SandboxDriver
from src.orchestrator.scoring_engine import calculate_report_scores
from src.orchestrator.rubric_12param import build_12_parameter_evaluations, build_13_section_final_report
from src.orchestrator.rubric_v2 import calculate_rubric_v2_evaluation
from src.orchestrator.plagiarism import check_plagiarism_for_job
from src.ai_service.chunker import chunk_repository_from_manifest
from src.ai_service.retriever import index_job_chunks, retrieve_hybrid_evidence
from src.ai_service.llm_client import AIExplanationService, CitationValidationError
from src.api.routers.metrics import JOBS_PROCESSED, JOB_DURATION

logger = logging.getLogger("orchestrator.pipeline")

SAMPLES_ROOT = Path("samples").resolve()


def _is_docker_available() -> bool:
    try:
        res = subprocess.run(["docker", "info"], capture_output=True, timeout=3)
        return res.returncode == 0
    except Exception:
        return False


def _resolve_sample_dir(github_url: str, repo_name: str) -> Optional[Path]:
    """Maps sample:// or github.com/samples/<name> URLs strictly to local /samples/<name>."""
    if github_url.startswith("https://github.com/samples/"):
        candidate = (SAMPLES_ROOT / repo_name).resolve()
        if candidate.exists() and candidate.parent == SAMPLES_ROOT:
            return candidate
    return None


def run_evaluation_job(job_id: str, db: Optional[Session] = None) -> None:
    """Runs the complete evaluation pipeline in the background for a single job_id."""
    own_session = db is None
    if own_session:
        db = SessionLocal()

    t0 = time.time()
    job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id

    try:
        job = db.query(Job).filter(Job.id == job_uuid).first()
        if not job:
            logger.error("Job %s not found; aborting pipeline.", job_id)
            return

        # Idempotency: do not re-create report if already generated
        existing_report = db.query(Report).filter(Report.job_id == job_uuid).first()
        if existing_report:
            logger.info("Report already exists for job %s; skipping duplicate run.", job_id)
            return

        submission = db.query(Submission).filter(Submission.id == job.submission_id).first()
        task = db.query(Task).filter(Task.id == submission.task_id).first()
        rubric = db.query(RubricVersion).filter(RubricVersion.id == task.rubric_version_id).first()

        # Transition: Queued -> Running
        job.state = "Running"
        job.attempt_count += 1
        job.started_at = datetime.now(timezone.utc)
        submission.submission_status = "PROCESSING"
        db.commit()

        sample_dir = _resolve_sample_dir(submission.github_url, submission.repository_name)
        clone_source = str(sample_dir) if sample_dir else submission.github_url

        with tempfile.TemporaryDirectory(prefix="eval_job_") as tmp_work:
            work_path = Path(tmp_work)
            fetcher = RepoFetcher()
            prep_res = fetcher.fetch_and_prepare(
                db=db,
                job_id=str(job.id),
                commit_hash=job.commit_hash,
                clone_url=clone_source,
                target_dir=work_path,
            )
            repo_dir = work_path / "repo"
            manifest_files = prep_res["files"]

            # Sandbox Execution (Phase 4)
            driver = SandboxDriver()
            if not sample_dir and _is_docker_available():
                sandbox_report = driver.run_docker_sandbox(repo_dir, str(job.id), job.commit_hash)
            elif sample_dir is not None:
                # Local /samples fixture: safe static inspection without host code execution
                sandbox_report = driver.run_static_local_sample_check(
                    repo_dir, str(job.id), job.commit_hash, manifest_files
                )
            else:
                # Non-sample repo without Docker daemon running: safe static check only, marked needs_manual_review
                sandbox_report = driver.run_static_local_sample_check(
                    repo_dir, str(job.id), job.commit_hash, manifest_files
                )
                sandbox_report["tool_metadata"]["sandbox_mode"] = "static_only_docker_offline"

            normalized_findings = driver.normalize_findings(
                sandbox_report, repo_dir=repo_dir, manifest_files=manifest_files
            )

            # Transition: AI Review (Phase 8)
            job.state = "AI Review"
            db.commit()

            chunks = chunk_repository_from_manifest(repo_dir, manifest_files)
            index_job_chunks(db, str(job.id), chunks)

            file_line_counts = {}
            for mf in manifest_files:
                fp = repo_dir / mf["path"]
                if fp.is_file():
                    file_line_counts[mf["path"]] = len(fp.read_text(encoding="utf-8", errors="ignore").splitlines())

            ai_service = AIExplanationService()
            could_run = sandbox_report["execution_status"] not in ("could_not_run", "timed_out", "oom_killed")

            # Collect all retrieved chunks across areas for Rubric v2.0 structured LLM analysis
            all_retrieved_chunks = []
            rag_queries = [
                ("func-core-implementation", "functionality", "main implementation business logic api endpoints tests"),
                ("qual-maintainability-review", "code_quality", "readability modularity functions classes error handling todo"),
                ("sec-auth-input-validation", "security", "auth token password secret input validation traversal sql"),
                ("perf-efficiency-review", "performance", "database query loop cache async timeout resource usage"),
                ("arch-project-structure", "architecture_docs", "README setup documentation module architecture config"),
            ]
            for criterion, cat, query in rag_queries:
                retrieved = retrieve_hybrid_evidence(db, str(job.id), query)
                all_retrieved_chunks.extend(retrieved)
                is_uncertain = (not could_run) or any(f["status"] == "needs_manual_review" for f in normalized_findings)
                try:
                    ai_finding = ai_service.explain_criterion(
                        criterion=criterion,
                        category=cat,
                        tool_summary=f"Sandbox status={sandbox_report['execution_status']}, tests passed={sandbox_report['test_suite_result']['passed']}, failed={sandbox_report['test_suite_result']['failed']}",
                        retrieved_chunks=retrieved,
                        manifest_files=manifest_files,
                        file_line_counts=file_line_counts,
                        is_uncertain=is_uncertain,
                    )
                    normalized_findings.append(driver.validate_finding(ai_finding))
                except CitationValidationError as cve:
                    logger.warning("Rejected invalid AI citation for job %s: %s", job.id, cve)

            # Persist all findings to database
            db.query(Finding).filter(Finding.job_id == job_uuid).delete()
            for f in normalized_findings:
                lr = f.get("line_range")
                db.add(
                    Finding(
                        job_id=job_uuid,
                        category=f["category"],
                        criterion=f["criterion"],
                        status=f["status"],
                        explanation=f["explanation"],
                        evidence=f["evidence"],
                        file_path=f.get("file_path"),
                        start_line=lr[0] if lr else None,
                        end_line=lr[1] if lr else None,
                        confidence=f["confidence"],
                        recommended_action=f.get("recommended_action"),
                        tool=f["tool"],
                        tool_version=f["tool_version"],
                    )
                )

            # Plagiarism Flag (Phase 9)
            plag_result = check_plagiarism_for_job(db, str(job.id))

            # Select Rubric v1.0 ONLY when explicitly pinned to legacy 'v1.0.0'; default all new evaluations to Rubric v2.0
            if rubric.version_tag == "v1.0.0":
                score_result = calculate_report_scores(
                    findings=normalized_findings,
                    weights=rubric.weights_json,
                    criteria_rules=rubric.criteria_rules_json,
                    could_run=could_run,
                    could_not_run_reason=sandbox_report.get("could_not_run_reason"),
                    rubric_version_tag=rubric.version_tag,
                    commit_hash=job.commit_hash,
                    tool_versions=sandbox_report["tool_metadata"],
                )
                param_evals = build_12_parameter_evaluations(
                    findings=normalized_findings,
                    manifest_files=manifest_files,
                    could_run=could_run,
                    could_not_run_reason=sandbox_report.get("could_not_run_reason"),
                    plagiarism_report=plag_result,
                )
                final_report = build_13_section_final_report(
                    student_id=submission.student_id,
                    task_id=submission.task_id,
                    submission_id=str(submission.id),
                    github_url=submission.github_url,
                    commit_hash=job.commit_hash,
                    project_overview=f"Automated evaluation for {submission.repository_owner}/{submission.repository_name} ({submission.primary_language}).",
                    parameter_evaluations=param_evals,
                    findings=normalized_findings,
                    has_critical_security_hold=score_result["has_critical_security_hold"],
                )
            else:
                # Rubric v2.0: 10-Parameter Evaluation System (with 4 Code Quality sub-parameters)
                readme_lines = sum(
                    file_line_counts.get(mf["path"], 0)
                    for mf in manifest_files
                    if mf["path"].lower().startswith("readme")
                )
                llm_v2 = ai_service.evaluate_rubric_v2(
                    tool_summary=f"Sandbox={sandbox_report['execution_status']}, tests passed={sandbox_report['test_suite_result']['passed']}, failed={sandbox_report['test_suite_result']['failed']}",
                    retrieved_chunks=all_retrieved_chunks,
                    manifest_files=manifest_files,
                    is_uncertain=(not could_run),
                    problem_statement=submission.problem_statement,
                )
                score_result = calculate_rubric_v2_evaluation(
                    findings=normalized_findings,
                    manifest_files=manifest_files,
                    could_run=could_run,
                    could_not_run_reason=sandbox_report.get("could_not_run_reason"),
                    plagiarism_report=plag_result,
                    readme_quality_lines=readme_lines,
                    llm_v2_analysis=llm_v2,
                    student_id=submission.student_id,
                    task_id=submission.task_id,
                    submission_id=str(submission.id),
                    github_url=submission.github_url,
                    commit_hash=job.commit_hash,
                    tool_versions=sandbox_report["tool_metadata"],
                    problem_statement=submission.problem_statement,
                )
                param_evals = score_result["parameter_evaluations"]
                final_report = score_result["final_report"]

            report = Report(
                job_id=job_uuid,
                rubric_version_id=rubric.id,
                commit_hash=job.commit_hash,
                tool_versions_json=score_result["tool_versions"],
                score_total=score_result["score_total"],
                category_scores_json=score_result["category_scores"],
                score_band=score_result["score_band"],
                has_critical_security_hold=score_result["has_critical_security_hold"],
                triage_queue=score_result["triage_queue"],
                plagiarism_report_json=plag_result,
                parameter_evaluations_json=param_evals,
                final_report_json=final_report,
                could_run=score_result["could_run"],
                could_not_run_reason=score_result["could_not_run_reason"],
                summary=score_result["summary"],
            )
            db.add(report)

            # Finalize job state: Awaiting Review (human reviewer approves certificate)
            job.state = "Awaiting Review"
            job.completed_at = datetime.now(timezone.utc)
            submission.submission_status = "COMPLETED"

            db.add(
                AuditLog(
                    entity_name="job",
                    entity_id=job_uuid,
                    actor_id="orchestrator-worker",
                    actor_role="system_worker",
                    action="job.evaluated",
                    changes_json={
                        "score_total": score_result["score_total"],
                        "score_band": score_result["score_band"],
                        "triage_queue": score_result["triage_queue"],
                        "has_critical_security_hold": score_result["has_critical_security_hold"],
                    },
                )
            )
            db.commit()

            duration = time.time() - t0
            JOB_DURATION.observe(duration)
            JOBS_PROCESSED.labels(outcome="success").inc()
            logger.info("Evaluation job %s finished in %.2fs -> Score %.2f", job.id, duration, score_result["score_total"])

    except Exception as exc:
        logger.exception("Evaluation job %s failed: %s", job_id, exc)
        db.rollback()
        try:
            job = db.query(Job).filter(Job.id == job_uuid).first()
            if job:
                job.state = "Failed"
                job.error_message = str(exc)
                sub = db.query(Submission).filter(Submission.id == job.submission_id).first()
                if sub:
                    sub.submission_status = "FAILED"
                db.commit()
        except Exception:
            pass
        JOBS_PROCESSED.labels(outcome="failed").inc()
    finally:
        if own_session:
            db.close()
