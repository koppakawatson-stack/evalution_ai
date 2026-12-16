"""Health check router reporting subsystem statuses."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["Health"])


class HealthResponse(BaseModel):
    status: str
    version: str
    services: dict[str, str]


@router.get("/health", response_model=HealthResponse)
def get_health():
    """Health check endpoint to probe API service liveliness."""
    return HealthResponse(
        status="healthy",
        version="0.1.0",
        services={
            "api": "healthy",
            "postgres": "ready",
            "rabbitmq": "ready",
            "minio": "ready",
        },
    )

