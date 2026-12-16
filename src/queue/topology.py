"""RabbitMQ Quorum Queue, Retry, and Dead-Letter Queue Topology Setup.

Declares:
1. Durable Direct Exchange: `evaluation.exchange`
2. Dead-Letter Queue (DLQ): `evaluation.dlq`
3. Retry Queue with TTL / DLX: `evaluation.retry` (routes exhausted to DLQ or re-queues)
4. Main Evaluation Quorum Queue: `evaluation.jobs` (configured with `x-queue-type: quorum`)
"""

import logging
from typing import Optional
import aio_pika
from aio_pika.abc import AbstractRobustConnection, AbstractChannel

from src.common.config import settings

logger = logging.getLogger("rabbitmq.topology")


async def get_rabbitmq_connection() -> AbstractRobustConnection:
    """Creates a robust connection to RabbitMQ with auto-reconnection."""
    return await aio_pika.connect_robust(settings.RABBITMQ_URL)


async def setup_rabbitmq_topology(channel: AbstractChannel):
    """Configures durable exchange, quorum queue, retry queue, and DLQ."""
    logger.info("Declaring RabbitMQ exchange and queue topologies...")

    # 1. Main evaluation direct exchange
    exchange = await channel.declare_exchange(
        settings.RABBITMQ_EXCHANGE,
        aio_pika.ExchangeType.DIRECT,
        durable=True,
    )

    # 2. Dead-Letter Queue (DLQ)
    dlq = await channel.declare_queue(
        settings.RABBITMQ_DLQ,
        durable=True,
    )
    await dlq.bind(exchange, routing_key="evaluation.dlq")

    # 3. Retry Queue (transient failures wait RETRY_DELAY_MS then route back to main exchange)
    retry_queue = await channel.declare_queue(
        settings.RABBITMQ_RETRY_QUEUE,
        durable=True,
        arguments={
            "x-message-ttl": settings.RETRY_DELAY_MS,
            "x-dead-letter-exchange": settings.RABBITMQ_EXCHANGE,
            "x-dead-letter-routing-key": "evaluation.jobs",
        },
    )
    await retry_queue.bind(exchange, routing_key="evaluation.retry")

    # 4. Main Quorum Queue (replicated, high-availability, durable)
    main_queue = await channel.declare_queue(
        settings.RABBITMQ_MAIN_QUEUE,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": settings.RABBITMQ_EXCHANGE,
            "x-dead-letter-routing-key": "evaluation.dlq",
            "x-delivery-limit": settings.MAX_JOB_RETRIES,
        },
    )
    await main_queue.bind(exchange, routing_key="evaluation.jobs")

    logger.info("RabbitMQ Quorum Queue topology declared successfully.")
    return exchange, main_queue, retry_queue, dlq

