"""Shared utility helpers."""

import uuid
from fastapi import HTTPException, status


def parse_uuid(value: str | uuid.UUID, field_name: str = "id") -> uuid.UUID:
    """Parses a UUID string or raises HTTP 400 Bad Request on malformed input."""
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid UUID format for '{field_name}': '{value}'",
        )
