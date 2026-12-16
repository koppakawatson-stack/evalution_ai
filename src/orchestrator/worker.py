"""Trusted Orchestrator Worker process entrypoint.

Consumes job messages from RabbitMQ quorum queue (`evaluation.jobs`),
invokes the evaluation pipeline asynchronously, and manages retries / DLQ.
"""

import asyncio
import json
import logging
import aio_pika

from src.common.config import settings
from src.queue.topology import get_rabbitmq_connection, setup_rabbitmq_topology
from src.orchestrator.pipeline import run_evaluation_job

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("orchestrator")


async def handle_message(message: aio_pika.IncomingMessage) -> None:
    """Processes a single {job_id, commit_hash} message with idempotent execution and DLQ fallback."""
    async with message.process(ignore_processed=True):
        try:
            payload = json.loads(message.body.decode("utf-8"))
            job_id = payload["job_id"]
            logger.info("Consumed evaluation job: %s", job_id)
            await asyncio.to_thread(run_evaluation_job, job_id)
            await message.ack()
        except Exception as exc:
            logger.error("Worker error processing message: %s", exc)
            retry_count = int((message.headers or {}).get("x-delivery-count", 0))
            if retry_count >= settings.MAX_JOB_RETRIES:
                logger.error("Max retries reached; rejecting to DLQ.")
                await message.reject(requeue=False)
            else:
                await message.nack(requeue=True)


async def main():
    logger.info("Initializing Orchestrator Worker...")
    logger.info("Connecting to RabbitMQ at %s", settings.RABBITMQ_URL)
    connection = await get_rabbitmq_connection()
    async with connection:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=2)
        _, main_queue, _, _ = await setup_rabbitmq_topology(channel)
        logger.info("Listening on Quorum Queue: %s", settings.RABBITMQ_MAIN_QUEUE)
        await main_queue.consume(handle_message)
        await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Stopped by user.")
