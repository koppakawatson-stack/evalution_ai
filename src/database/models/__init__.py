"""SQLAlchemy models for all entities designed in Phase 0 and Phase 2."""

import uuid
from datetime import datetime
from sqlalchemy import (
    Column,
    String,
    Boolean,
    Integer,
    Numeric,
    DateTime,
    ForeignKey,
    Text,
    BigInteger,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from pgvector.sqlalchemy import Vector

from src.database.session import Base


class RubricVersion(Base):
    __tablename__ = "rubric_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    version_tag = Column(String(64), nullable=False, unique=True)
    title = Column(String(255), nullable=False)
    weights_json = Column(JSONB, nullable=False)
    criteria_rules_json = Column(JSONB, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class Task(Base):
    """Assigned internship coding project/task with language constraints."""
    __tablename__ = "tasks"

    id = Column(String(128), primary_key=True)  # e.g., 'task-python-intern-01'
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    rubric_version_id = Column(
        UUID(as_uuid=True), ForeignKey("rubric_versions.id"), nullable=False
    )
    allowed_languages = Column(JSONB, nullable=True)  # e.g. ["Python", "JavaScript"] or null (any)
    max_repository_size_kb = Column(Integer, nullable=False, default=102400)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


class Submission(Base):
    __tablename__ = "submissions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    student_id = Column(String(128), nullable=False, index=True)
    task_id = Column(String(128), ForeignKey("tasks.id"), nullable=False, index=True)
    github_url = Column(String(512), nullable=False)
    repository_owner = Column(String(128), nullable=False)
    repository_name = Column(String(128), nullable=False)
    branch = Column(String(128), nullable=False, default="main")
    commit_hash = Column(String(64), nullable=False)
    problem_statement = Column(Text, nullable=True)
    primary_language = Column(String(64), nullable=True)
    detected_languages = Column(JSONB, nullable=True)
    repository_size_kb = Column(Integer, nullable=False, default=0)
    validation_status = Column(String(32), nullable=False, default="VALIDATED")
    submission_status = Column(String(32), nullable=False, default="PENDING")  # PENDING, PROCESSING, COMPLETED, FAILED
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


class Job(Base):
    __tablename__ = "jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    submission_id = Column(
        UUID(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    commit_hash = Column(String(64), nullable=False)
    # States: PENDING, QUEUED, PROCESSING, COMPLETED, FAILED, RETRYING, DEAD_LETTERED
    state = Column(String(32), nullable=False, default="PENDING", index=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=3)
    error_message = Column(Text, nullable=True)
    queued_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    __table_args__ = (
        UniqueConstraint("submission_id", "commit_hash", name="uq_submission_commit"),
    )


class OutboxEvent(Base):
    """Transactional Outbox event to ensure reliable RabbitMQ publishing."""
    __tablename__ = "outbox_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_type = Column(String(64), nullable=False, default="evaluation.job.created")
    # Payload contains strictly job_id and commit_hash
    payload = Column(JSONB, nullable=False)
    status = Column(String(32), nullable=False, default="PENDING", index=True)  # PENDING, PUBLISHED, FAILED
    retry_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow, index=True)
    published_at = Column(DateTime(timezone=True), nullable=True)


class Manifest(Base):
    __tablename__ = "manifests"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    commit_hash = Column(String(64), nullable=False)
    total_files = Column(Integer, nullable=False)
    total_bytes = Column(BigInteger, nullable=False)
    archive_s3_key = Column(String(512), nullable=False)
    files_json = Column(JSONB, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class CodeChunk(Base):
    __tablename__ = "code_chunks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_path = Column(String(512), nullable=False)
    start_line = Column(Integer, nullable=False)
    end_line = Column(Integer, nullable=False)
    chunk_type = Column(String(64), nullable=False)
    content = Column(Text, nullable=False)
    embedding = Column(Vector(1536), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class Finding(Base):
    __tablename__ = "findings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category = Column(String(64), nullable=False, index=True)
    criterion = Column(String(128), nullable=False)
    status = Column(String(32), nullable=False, index=True)
    explanation = Column(Text, nullable=False)
    evidence = Column(Text, nullable=False)
    file_path = Column(String(512), nullable=True)
    start_line = Column(Integer, nullable=True)
    end_line = Column(Integer, nullable=True)
    confidence = Column(String(32), nullable=False)
    recommended_action = Column(Text, nullable=True)
    tool = Column(String(64), nullable=False)
    tool_version = Column(String(64), nullable=False)
    raw_tool_output = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class Report(Base):
    __tablename__ = "reports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    rubric_version_id = Column(
        UUID(as_uuid=True), ForeignKey("rubric_versions.id"), nullable=False
    )
    commit_hash = Column(String(64), nullable=False)
    tool_versions_json = Column(JSONB, nullable=False)
    score_total = Column(Numeric(5, 2), nullable=False)
    category_scores_json = Column(JSONB, nullable=False)
    score_band = Column(String(32), nullable=False)
    has_critical_security_hold = Column(Boolean, nullable=False, default=False)
    triage_queue = Column(String(32), nullable=False, default="needs_review")
    plagiarism_report_json = Column(JSONB, nullable=True)
    parameter_evaluations_json = Column(JSONB, nullable=True)
    final_report_json = Column(JSONB, nullable=True)
    could_run = Column(Boolean, nullable=False, default=True)
    could_not_run_reason = Column(Text, nullable=True)
    summary = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class Review(Base):
    __tablename__ = "reviews"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reviewer_id = Column(String(128), nullable=False)
    decision = Column(String(32), nullable=False)
    reason = Column(Text, nullable=False)
    score_override = Column(Numeric(5, 2), nullable=True)
    certificate_eligible = Column(Boolean, nullable=False, default=False)
    is_qc_sample = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_name = Column(String(64), nullable=False, index=True)
    entity_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    actor_id = Column(String(128), nullable=False)
    actor_role = Column(String(64), nullable=False)
    action = Column(String(64), nullable=False)
    changes_json = Column(JSONB, nullable=True)
    ip_address = Column(String(45), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow, index=True)
