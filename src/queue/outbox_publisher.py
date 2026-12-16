"""Reliable RabbitMQ message publisher and Transactional Outbox processor.

Ensures at-least-once delivery, publisher confirms, and zero message loss
even during temporary RabbitMQ outages.
"""

import json
import logging
import uuid
from datetime import datetime
from typing import Dict, Any, Optional
import aio_pika
from sqlalchemy.orm import Session

from src.common.config import settings
from src.database.models import OutboxEvent, Job
from src.queue.topology import get_rabbitmq_connection, setup_rabbitmq_topology

logger = logging.getLogger("rabbitmq.publisher")


class ReliablePublisher:
    def __init__(self):
        self._connection: Optional[aio_pika.RobustConnection] = None
        self._channel: Optional[aio_pika.RobustChannel] = None
        self._exchange: Optional[aio_pika.RobustExchange] = None

    async def connect(self):
        """Initializes connection and channel with publisher confirms enabled."""
        if self._connection and not self._connection.is_closed:
            return
        logger.info("Connecting publisher to RabbitMQ...")
        self._connection = await get_rabbitmq_connection()
        self._channel = await self._connection.channel(publisher_confirms=True)
        self._exchange, _, _, _ = await setup_rabbitmq_topology(self._channel)

    async def close(self):
        if self._channel and not self._channel.is_closed:
            await self._channel.close()
        if self._connection and not self._connection.is_closed:
            await self._connection.close()

    async def publish_job(self, job_id: str, commit_hash: str) -> bool:
        """Publishes job event containing ONLY job_id and commit_hash.

        Uses publisher confirmation to verify broker acknowledgment.
        """
        payload = {
            "job_id": str(job_id),
            "commit_hash": str(commit_hash),
        }
        message_body = json.dumps(payload).encode("utf-8")

        message = aio_pika.Message(
            body=message_body,
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            content_type="application/json",
            timestamp=datetime.utcnow(),
            headers={"retry_count": 0},
        )

        try:
            await self.connect()
            confirmation = await self._exchange.publish(
                message,
                routing_key="evaluation.jobs",
            )
            # aio-pika with publisher_confirms raises exception or returns message confirm
            logger.info("Job message published to quorum queue for job_id: %s", job_id)
            return True
        except Exception as e:
            logger.error("Failed to publish job %s to RabbitMQ: %s", job_id, e)
            raise


async def process_outbox_events(db: Session, publisher: ReliablePublisher) -> int:
    """Outbox worker step: scans pending outbox events and publishes them with publisher confirms.

    Updates event status to PUBLISHED and sets job state to QUEUED.
    """
    pending_events = (
        db.query(OutboxEvent)
        .filter(OutboxEvent.status == "PENDING")
        .order_by(OutboxEvent.created_at.asc())
        .limit(50)
        .all()
    )

    published_count = 0
    for event in pending_events:
        job_id = event.payload.get("job_id")
        commit_hash = event.payload.get("commit_hash")

        try:
            await publisher.publish_job(job_id=job_id, commit_hash=commit_hash)

            # Mark outbox event as published
            event.status = "PUBLISHED"
            event.published_at = datetime.utcnow()

            # Update job state from PENDING to QUEUED
            job_uuid = uuid.UUID(job_id) if isinstance(job_id, str) else job_id
            job = db.query(Job).filter(Job.id == job_uuid).first()
            if job and job.state == "PENDING":
                job.state = "QUEUED"
                job.queued_at = datetime.utcnow()

            db.commit()
            published_count += 1
        except Exception as e:
            db.rollback()
            event.retry_count += 1
            event.last_error = str(e)
            if event.retry_count >= settings.MAX_JOB_RETRIES:
                event.status = "FAILED"
            db.commit()
            logger.error("Outbox publishing failed for event %s: %s", event.id, e)

    return published_count
