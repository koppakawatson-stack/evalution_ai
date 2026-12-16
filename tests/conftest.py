"""Shared pytest configuration."""

import pytest
from src.common.config import settings


@pytest.fixture(autouse=True)
def _enable_dev_header_auth_for_integration_tests(monkeypatch):
    """Enables header auth during test runs unless a test overrides it explicitly."""
    monkeypatch.setattr(settings, "ALLOW_DEV_HEADER_AUTH", True)
