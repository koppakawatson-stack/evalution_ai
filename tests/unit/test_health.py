from src.api.routers.health import get_health, HealthResponse
from src.api.main import app, root


def test_health_router_logic():
    response = get_health()
    assert isinstance(response, HealthResponse)
    assert response.status == "healthy"
    assert response.version == "0.1.0"
    assert response.services["api"] == "healthy"
    assert response.services["postgres"] == "ready"
    assert response.services["rabbitmq"] == "ready"
    assert response.services["minio"] == "ready"


def test_root_endpoint_logic():
    data = root()
    assert "message" in data
    assert data["docs"] == "/docs"
    assert data["health"] == "/health"
