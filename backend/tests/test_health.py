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


def test_release_configuration_hides_docs_and_restricts_hosts(tmp_path, monkeypatch):
    runtime = tmp_path / "release"
    monkeypatch.setenv("REFYN_STORAGE_ROOT", str(runtime))
    monkeypatch.setenv("REFYN_HIDE_API_DOCS", "1")
    monkeypatch.setenv("REFYN_TRUSTED_HOSTS", "refyn.example.test, localhost")
    monkeypatch.setenv("REFYN_SECURE_COOKIE", "1")
    with TestClient(create_app(), base_url="https://refyn.example.test") as public:
        assert public.get("/api/v1/health").status_code == 200
        assert (
            public.get("/api/v1/health", headers={"Host": "other.test"}).status_code
            == 400
        )
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert public.get(path).status_code == 404
        response = public.post("/api/v1/sessions", headers={"X-Refyn-Import": "1"})
        assert response.status_code == 200
        assert "secure" in response.headers["set-cookie"].lower()
        assert public.app.state.import_store.root == runtime
