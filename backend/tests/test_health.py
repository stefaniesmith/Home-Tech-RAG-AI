from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from hometech.core.config import Settings
from hometech.main import create_app


@pytest.fixture
def client():
    with TestClient(create_app(Settings(_env_file=None))) as client:
        client.app.state.engine.dispose()
        client.app.state.s3.close()
        client.app.state.http.close()
        client.app.state.engine = MagicMock()
        client.app.state.s3 = MagicMock()
        client.app.state.http = MagicMock()
        yield client


def test_live_does_not_require_dependencies(client):
    client.app.state.engine.connect.side_effect = RuntimeError("offline")
    assert client.get("/api/health/live").json() == {"status": "ok"}


def test_ready_checks_all_dependencies(client):
    response = client.get("/api/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"postgres": "ok", "storage": "ok", "qdrant": "ok"},
    }
    client.app.state.s3.head_bucket.assert_called_once_with(Bucket="manuals")
    client.app.state.http.get.assert_called_once_with("/readyz")


@pytest.mark.parametrize("dependency", ["postgres", "storage", "qdrant"])
def test_unavailable_dependency_returns_503_without_leaking_errors(client, dependency):
    error = RuntimeError("private connection details")
    if dependency == "postgres":
        client.app.state.engine.connect.side_effect = error
    elif dependency == "storage":
        client.app.state.s3.head_bucket.side_effect = error
    else:
        client.app.state.http.get.return_value.raise_for_status.side_effect = httpx.ConnectError(
            "private endpoint"
        )
    response = client.get("/api/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"][dependency] == "unavailable"
    assert "private" not in response.text
