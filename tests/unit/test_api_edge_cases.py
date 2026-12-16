import jwt
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.common.config import settings

client = TestClient(app)


def test_malformed_uuid_returns_400_instead_of_500():
    headers = {"X-Student-Id": "admin-1", "X-User-Role": "admin"}

    assert client.get("/api/v1/jobs/not-a-uuid", headers=headers).status_code == 400
    assert client.get("/api/v1/submissions/bad-uuid", headers=headers).status_code == 400
    assert client.post("/api/v1/submissions/bad-uuid/resubmit", headers=headers).status_code == 400
    assert client.get("/api/v1/reports/invalid-id", headers=headers).status_code == 400
    assert client.get("/api/v1/reviews/invalid-id/audit", headers=headers).status_code == 400
    assert (
        client.post(
            "/api/v1/reviews/invalid-id",
            json={"decision": "approved", "reason": "Valid reason text"},
            headers=headers,
        ).status_code
        == 400
    )


def test_header_spoofing_blocked_when_dev_header_auth_disabled(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_DEV_HEADER_AUTH", False)
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "INTERNAL_GATEWAY_SECRET", "")

    spoofed = {"X-Student-Id": "attacker", "X-User-Role": "admin"}
    resp = client.get("/api/v1/admin/jobs", headers=spoofed)
    assert resp.status_code == 401


def test_valid_jwt_authenticates_even_when_dev_header_auth_disabled(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_DEV_HEADER_AUTH", False)
    monkeypatch.setattr(settings, "DEBUG", False)

    token = jwt.encode(
        {"sub": "jwt-admin-1", "role": "admin"},
        settings.SECRET_KEY,
        algorithm="HS256",
    )
    resp = client.get("/api/v1/admin/jobs", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


def test_valid_internal_gateway_secret_authenticates(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_DEV_HEADER_AUTH", False)
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "INTERNAL_GATEWAY_SECRET", "gw-secret-123")

    bad_gw = {
        "X-Student-Id": "attacker",
        "X-User-Role": "admin",
        "X-Internal-Gateway-Secret": "wrong",
    }
    assert client.get("/api/v1/admin/jobs", headers=bad_gw).status_code == 401

    good_gw = {
        "X-Student-Id": "gw-admin",
        "X-User-Role": "admin",
        "X-Internal-Gateway-Secret": "gw-secret-123",
    }
    assert client.get("/api/v1/admin/jobs", headers=good_gw).status_code == 200
