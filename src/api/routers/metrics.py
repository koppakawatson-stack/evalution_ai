"""Prometheus metrics endpoint (Phase 10).

Tracks queue depth, failure rate, dead-letter queue count, processing latency,
worker availability, and LLM cost per submission.
"""

from fastapi import APIRouter, Depends, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy.orm import Session

from src.database.session import get_db
from src.database.models import Job

router = APIRouter(tags=["Observability"])

QUEUE_DEPTH = Gauge(
    "evaluation_queue_depth",
    "Number of jobs currently pending or queued for evaluation",
)
DLQ_DEPTH = Gauge(
    "evaluation_dlq_jobs",
    "Number of jobs that failed or reached dead-letter state",
)
WORKER_AVAILABILITY = Gauge(
    "evaluation_worker_available",
    "Worker availability status (1=available, 0=unavailable)",
)
JOBS_PROCESSED = Counter(
    "evaluation_jobs_processed_total",
    "Total evaluation jobs processed by outcome",
    ["outcome"],
)
JOB_DURATION = Histogram(
    "evaluation_job_duration_seconds",
    "End-to-end background job evaluation duration in seconds",
    buckets=(0.5, 1.0, 5.0, 15.0, 30.0, 60.0, 120.0),
)
LLM_COST_USD = Counter(
    "evaluation_llm_cost_usd_total",
    "Cumulative estimated LLM API cost in USD",
)

WORKER_AVAILABILITY.set(1)


@router.get("/metrics")
def prometheus_metrics(db: Session = Depends(get_db)):
    """Exposes Prometheus text exposition format metrics."""
    try:
        pending_count = db.query(Job).filter(Job.state.in_(["PENDING", "QUEUED", "Submitted", "Queued"])).count()
        dlq_count = db.query(Job).filter(Job.state.in_(["FAILED", "DEAD_LETTERED", "Failed"])).count()
        QUEUE_DEPTH.set(pending_count)
        DLQ_DEPTH.set(dlq_count)
    except Exception:
        pass

    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
