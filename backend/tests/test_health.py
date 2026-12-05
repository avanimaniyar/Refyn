import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "imports")) as test_client:
        yield test_client


def test_health_returns_minimal_json(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok"}


def test_unversioned_health_is_unavailable(client: TestClient) -> None:
    assert client.get("/health").status_code == 404
