import uuid
import json
import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.database.session import Base
from src.database.models import OutboxEvent, Job
from src.queue.outbox_publisher import ReliablePublisher, process_outbox_events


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
    yield db
    db.close()


def test_publisher_publish_job():
    async def _test():
        mock_exchange = AsyncMock()
        mock_channel = AsyncMock()
        mock_connection = AsyncMock()
        mock_connection.is_closed = False
        mock_channel.is_closed = False

        publisher = ReliablePublisher()
        publisher._connection = mock_connection
        publisher._channel = mock_channel
        publisher._exchange = mock_exchange

        res = await publisher.publish_job(
            job_id="123e4567-e89b-12d3-a456-426614174000",
            commit_hash="a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
        )

        assert res is True
        assert mock_exchange.publish.called
        published_message = mock_exchange.publish.call_args[0][0]
        payload = json.loads(published_message.body.decode("utf-8"))
        assert payload["job_id"] == "123e4567-e89b-12d3-a456-426614174000"
        assert payload["commit_hash"] == "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"
        # Zero sensitive leak verification
        assert "student_id" not in payload
        assert "token" not in payload

    asyncio.run(_test())


def test_outbox_processor_success(in_memory_db):
    async def _test():
        job_id = uuid.uuid4()
        sub_id = uuid.uuid4()

        job = Job(
            id=job_id,
            submission_id=sub_id,
            commit_hash="abc1234567890",
            state="PENDING",
        )
        in_memory_db.add(job)

        event = OutboxEvent(
            id=uuid.uuid4(),
            event_type="evaluation.job.created",
            payload={"job_id": str(job_id), "commit_hash": "abc1234567890"},
            status="PENDING",
        )
        in_memory_db.add(event)
        in_memory_db.commit()

        mock_publisher = MagicMock(spec=ReliablePublisher)
        mock_publisher.publish_job = AsyncMock(return_value=True)

        processed = await process_outbox_events(in_memory_db, mock_publisher)

        assert processed == 1
        in_memory_db.refresh(event)
        in_memory_db.refresh(job)

        assert event.status == "PUBLISHED"
        assert event.published_at is not None
        assert job.state == "QUEUED"
        assert job.queued_at is not None

    asyncio.run(_test())


def test_outbox_processor_broker_failure_retries(in_memory_db):
    async def _test():
        job_id = uuid.uuid4()
        event = OutboxEvent(
            id=uuid.uuid4(),
            event_type="evaluation.job.created",
            payload={"job_id": str(job_id), "commit_hash": "abc1234"},
            status="PENDING",
            retry_count=0,
        )
        in_memory_db.add(event)
        in_memory_db.commit()

        mock_publisher = MagicMock(spec=ReliablePublisher)
        mock_publisher.publish_job = AsyncMock(side_effect=ConnectionError("RabbitMQ Down"))

        processed = await process_outbox_events(in_memory_db, mock_publisher)

        assert processed == 0
        in_memory_db.refresh(event)
        assert event.status == "PENDING"
        assert event.retry_count == 1
        assert "RabbitMQ Down" in event.last_error

    asyncio.run(_test())
