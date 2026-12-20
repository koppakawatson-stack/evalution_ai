"""Submission domain service implementing repository validation,

idempotent job creation, and transactional outbox staging.
"""

import uuid
from datetime import datetime
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException, status

from src.common.config import settings
from src.database.models import Submission, Job, Task, OutboxEvent, AuditLog
from src.services.github_app import (
    GitHubAppService,
    RepositoryNotFoundError,
    RepositoryAccessDeniedError,
    BranchNotFoundError,
    RepositoryOversizedError,
    UnsupportedLanguageError,
    GitHubAppError,
)
from src.common.security.url_validator import GitHubUrlValidationError


class SubmissionService:
    def __init__(self, github_service: Optional[GitHubAppService] = None):
        self.github_service = github_service or GitHubAppService()

    def submit_repository(
        self,
        db: Session,
        student_id: str,
        task_id: str,
        github_url: str,
        branch: Optional[str] = None,
        problem_statement: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Validates submission, performs GitHub checks, creates submission/job records

        inside a database transaction, and registers an outbox event.
        Guarantees strict idempotency for (submission_id, commit_hash).
        """
        # 1. Fetch Task
        task = db.query(Task).filter(Task.id == task_id, Task.is_active.is_(True)).first()
        if not task:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Task '{task_id}' does not exist or is not currently active.",
            )

        # 2. GitHub Read-Only Pre-flight Validation
        try:
            repo_meta = self.github_service.validate_repository(
                github_url=github_url,
                branch=branch,
                allowed_languages=task.allowed_languages,
                max_size_kb=task.max_repository_size_kb,
            )
        except GitHubUrlValidationError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
        except RepositoryNotFoundError as e:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
        except RepositoryAccessDeniedError as e:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
        except BranchNotFoundError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
        except RepositoryOversizedError as e:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(e))
        except UnsupportedLanguageError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
        except GitHubAppError as e:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

        owner = repo_meta["owner"]
        repo_name = repo_meta["name"]
        commit_hash = repo_meta["commit_hash"]
        target_branch = repo_meta["branch"]
        primary_lang = repo_meta["primary_language"]
        detected_langs = repo_meta["detected_languages"]
        size_kb = repo_meta["size_kb"]
        cleaned_problem_statement = (problem_statement or "").strip() or None

        # 3. Database Transaction: Check existing submission for student + task
        existing_sub = (
            db.query(Submission)
            .filter(
                Submission.student_id == student_id,
                Submission.task_id == task_id,
                Submission.github_url == repo_meta["normalized_url"],
            )
            .first()
        )

        try:
            if existing_sub:
                submission = existing_sub
                # Check if a job already exists for this exact commit
                existing_job = (
                    db.query(Job)
                    .filter(
                        Job.submission_id == submission.id,
                        Job.commit_hash == commit_hash,
                    )
                    .first()
                )
                if existing_job:
                    # Idempotent match: return existing job and submission without duplicating queue event
                    return {
                        "success": True,
                        "submission_id": str(submission.id),
                        "job_id": str(existing_job.id),
                        "is_duplicate": True,
                        "status": "VALIDATED",
                        "repository": {
                            "owner": owner,
                            "name": repo_name,
                            "branch": target_branch,
                            "commit_hash": commit_hash,
                            "primary_language": primary_lang,
                            "languages": detected_langs,
                            "size_kb": size_kb,
                        },
                        "validation": repo_meta["validation"],
                    }

                # New commit on existing submission
                submission.commit_hash = commit_hash
                submission.branch = target_branch
                if cleaned_problem_statement is not None:
                    submission.problem_statement = cleaned_problem_statement
                submission.primary_language = primary_lang
                submission.detected_languages = detected_langs
                submission.repository_size_kb = size_kb
                submission.updated_at = datetime.utcnow()
            else:
                # Create brand new submission record
                submission = Submission(
                    student_id=student_id,
                    task_id=task_id,
                    github_url=repo_meta["normalized_url"],
                    repository_owner=owner,
                    repository_name=repo_name,
                    branch=target_branch,
                    commit_hash=commit_hash,
                    problem_statement=cleaned_problem_statement,
                    primary_language=primary_lang,
                    detected_languages=detected_langs,
                    repository_size_kb=size_kb,
                    validation_status="VALIDATED",
                    submission_status="PENDING",
                )
                db.add(submission)
                db.flush()

            # 4. Create Evaluation Job (PENDING state)
            job = Job(
                submission_id=submission.id,
                commit_hash=commit_hash,
                state="PENDING",
                attempt_count=0,
                max_attempts=settings.MAX_JOB_RETRIES,
            )
            db.add(job)
            db.flush()

            # 5. Create Transactional Outbox Event (strictly containing job_id and commit_hash)
            outbox_event = OutboxEvent(
                event_type="evaluation.job.created",
                payload={
                    "job_id": str(job.id),
                    "commit_hash": commit_hash,
                },
                status="PENDING",
            )
            db.add(outbox_event)

            # 6. Audit Log Entry
            audit = AuditLog(
                entity_name="submission",
                entity_id=submission.id,
                actor_id=student_id,
                actor_role="student",
                action="submission.created",
                changes_json={
                    "job_id": str(job.id),
                    "commit_hash": commit_hash,
                    "branch": target_branch,
                },
            )
            db.add(audit)

            # Commit the atomic transaction
            db.commit()
            db.refresh(submission)
            db.refresh(job)

            return {
                "success": True,
                "submission_id": str(submission.id),
                "job_id": str(job.id),
                "is_duplicate": False,
                "status": "VALIDATED",
                "repository": {
                    "owner": owner,
                    "name": repo_name,
                    "branch": target_branch,
                    "commit_hash": commit_hash,
                    "primary_language": primary_lang,
                    "languages": detected_langs,
                    "size_kb": size_kb,
                },
                "validation": repo_meta["validation"],
            }

        except IntegrityError:
            db.rollback()
            # In case of concurrent race condition on (submission_id, commit_hash)
            existing_job = (
                db.query(Job)
                .join(Submission, Job.submission_id == Submission.id)
                .filter(
                    Submission.student_id == student_id,
                    Submission.task_id == task_id,
                    Job.commit_hash == commit_hash,
                )
                .first()
            )
            if existing_job:
                return {
                    "success": True,
                    "submission_id": str(existing_job.submission_id),
                    "job_id": str(existing_job.id),
                    "is_duplicate": True,
                    "status": "VALIDATED",
                    "repository": {
                        "owner": owner,
                        "name": repo_name,
                        "branch": target_branch,
                        "commit_hash": commit_hash,
                        "primary_language": primary_lang,
                        "languages": detected_langs,
                        "size_kb": size_kb,
                    },
                    "validation": repo_meta["validation"],
                }
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A concurrent submission conflict occurred. Please retry.",
            )
