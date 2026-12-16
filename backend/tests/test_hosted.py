import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse
from test_acceptance import fixture_bytes
from test_exports import run_bundle
from test_ingestion import API, MUTATION, confirm, upload

from app.ingestion.validation import ImportErrorResponse, Limits
from app.ingress import HostedIngress, MinuteBudget
from app.main import create_app


@pytest.fixture
def hosted_app(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    for name in ("assets", "fonts"):
        (dist / name).mkdir(parents=True)
    (dist / "favicon.ico").write_bytes(b"icon fixture")
    (dist / "assets" / "main.js").write_text("export {}", encoding="utf-8")
    (dist / "index.html").write_text(
        '<html><head><script src="/assets/main.js"></script></head><body>Refyn</body></html>',
        encoding="utf-8",
    )
    (tmp_path / "private.txt").write_text("private", encoding="utf-8")
    monkeypatch.setenv("REFYN_PROFILE", "hosted")
    monkeypatch.setenv("REFYN_FRONTEND_DIST", str(dist))
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "refyn.example.test")
    return create_app(tmp_path / "storage")


@pytest.fixture
def browser(hosted_app):
    with TestClient(hosted_app, base_url="https://refyn.example.test") as client:
        yield client


@pytest.mark.parametrize(
    "route",
    [
        "/",
        "/workspace",
        *[
            f"/workspace/{slug}"
            for slug in (
                "overview",
                "data-explorer",
                "data-quality",
                "clean",
                "transform",
                "pipelines",
                "analytics",
                "ml-readiness",
                "comparison",
                "history",
                "export",
            )
        ],
    ],
)
def test_production_navigation_and_refresh(browser, route):
    for _ in range(2):
        response = browser.get(route)
        assert response.status_code == 200
        assert '<meta name="refyn-hosted"' in response.text
        assert '"cells": 500000' in response.text
    assert browser.head(route).content == b""


def test_static_and_api_errors(browser):
    assert browser.get("/assets/main.js").text == "export {}"
    icon = browser.get("/favicon.ico")
    assert icon.status_code == 200
    assert icon.headers["content-type"] == "image/x-icon"
    assert icon.content == b"icon fixture"
    assert browser.head("/favicon.ico").content == b""
    for route in (
        "/assets/missing.js",
        "/fonts/operator/switzer.woff2",
        "/assets/%2e%2e/%2e%2e/private.txt",
        "/private.txt",
        "/workspace/invalid",
        "/docs",
        "/redoc",
        "/openapi.json",
        f"{API}/missing",
    ):
        response = browser.get(route)
        assert response.status_code == 404, route
        assert "<html>" not in response.text
    assert browser.get(f"{API}/health").json() == {"status": "ok"}
    assert (
        browser.get(
            f"{API}/health",
            headers={
                "Host": "untrusted.test",
                "X-Forwarded-Host": "refyn.example.test",
            },
        ).status_code
        == 400
    )


def test_session_security_and_workspace_capacity(browser, hosted_app):
    path = f"{API}/sessions"
    assert browser.post(path).status_code == 403
    assert (
        browser.post(
            path,
            headers={
                **MUTATION,
                "Origin": "https://other.test",
                "X-Forwarded-Host": "other.test",
            },
        ).status_code
        == 403
    )
    assert (
        browser.post(
            path, headers={**MUTATION, "Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    session = browser.post(
        path, headers={**MUTATION, "Origin": "https://refyn.example.test"}
    )
    assert session.status_code == 200
    cookie = session.headers["set-cookie"].lower()
    for attribute in ("secure", "httponly", "samesite=strict", "path=/api/v1"):
        assert attribute in cookie
    second = TestClient(hosted_app, base_url=str(browser.base_url))
    third = TestClient(hosted_app, base_url=str(browser.base_url))
    assert second.post(path, headers=MUTATION).status_code == 200
    assert third.post(path, headers=MUTATION).status_code == 429
    assert browser.post(path, headers=MUTATION).status_code == 200
    assert second.delete(path + "/current", headers=MUTATION).status_code == 204
    assert third.post(path, headers=MUTATION).status_code == 200


def test_hosted_body_and_attempt_limits(hosted_app, monkeypatch):
    monkeypatch.setenv("REFYN_SESSION_ATTEMPTS_PER_MINUTE", "1")
    monkeypatch.setenv("REFYN_UPLOAD_ATTEMPTS_PER_MINUTE", "3")
    with TestClient(hosted_app, base_url="https://refyn.example.test") as browser:
        assert browser.post(f"{API}/sessions", headers=MUTATION).status_code == 200
        denied = browser.post(
            f"{API}/sessions",
            headers={
                **MUTATION,
                "X-Forwarded-For": "192.0.2.21",
            },
        )
        assert denied.status_code == 429 and denied.headers["retry-after"] == "60"

        oversized = browser.post(
            f"{API}/datasets/import/confirm",
            headers=MUTATION,
            content=iter([b"x" * 3000, b"x" * 2000]),
        )
        assert oversized.status_code == 413
        oversized = upload(browser, "oversized.csv", b"a" * (5 * 1024**2 + 1))
        assert oversized.status_code == 413
        oversized = upload(browser, "too-many-rows.csv", b"a\n" + b"1\n" * 25_001)
        assert oversized.json()["error"]["code"] == "DATASET_LIMIT"
        columns = ",".join(f"c{i}" for i in range(51)).encode()
        oversized = upload(
            browser, "too-wide.csv", columns + b"\n" + b"1," * 50 + b"1\n"
        )
        assert oversized.json()["error"]["code"] == "DATASET_LIMIT"
        assert (
            upload(browser, "valid.csv", b"a\n1\n").json()["error"]["code"]
            == "RATE_LIMIT"
        )


def test_hosted_quota_profile(monkeypatch):
    monkeypatch.delenv("REFYN_PROFILE", raising=False)
    assert (Limits().upload, Limits().versions) == (20 * 1024**2, 20)
    monkeypatch.setenv("REFYN_PROFILE", "hosted")
    limits = Limits()
    assert (limits.rows, limits.columns, limits.cells, limits.versions) == (
        25_000,
        50,
        500_000,
        10,
    )
    with pytest.raises(ImportErrorResponse, match="row, column, or cell"):
        limits.shape(10_001, 50)
    monkeypatch.setenv("REFYN_MAX_ROWS", "1000")
    assert Limits().rows == 1000


@pytest.mark.parametrize("kind", ["csv", "xlsx", "json"])
def test_synthetic_hosted_import_to_export(browser, hosted_app, kind, tmp_path):
    assert browser.post(f"{API}/sessions", headers=MUTATION).status_code == 200
    source = fixture_bytes(kind)
    staged = upload(browser, f"synthetic.{kind}", source)
    assert staged.status_code == 200, staged.text
    preview = staged.json()
    if kind == "xlsx":
        preview = browser.patch(
            f"{API}/datasets/import/preview/{preview['staged_import_id']}",
            headers=MUTATION,
            json={"sheet": "Orders"},
        ).json()
    applied = confirm(browser, preview)
    assert applied.status_code == 200, applied.text
    dataset = applied.json()
    path = f"{API}/datasets/{dataset['id']}"
    params = {"version_id": dataset["active_version"]["id"]}
    for suffix in (
        "profile",
        "quality",
        "analytics/summary",
        "exports",
        "exports/quality-report",
    ):
        result = browser.get(f"{path}/{suffix}", params=params)
        assert result.status_code == 200, result.text
    capabilities = browser.get(f"{path}/exports", params=params).json()
    assert capabilities["max_artifact_bytes"] == 16 * 1024**2
    assert capabilities["max_xlsx_cells"] == 100_000
    for fmt in ("csv", "xlsx", "json"):
        result = browser.get(f"{path}/exports/data", params={**params, "format": fmt})
        assert result.status_code == 200 and result.content
        assert result.headers["cache-control"] == "no-store"
    run_bundle(browser, dataset, source, tmp_path / "replay")
    stranger = TestClient(hosted_app, base_url=str(browser.base_url))
    assert stranger.post(f"{API}/sessions", headers=MUTATION).status_code == 200
    assert (
        stranger.get(
            f"{path}/exports/data", params={**params, "format": "csv"}
        ).status_code
        == 404
    )


def test_ingress_bounds_queue_and_serializes_dataset_requests(monkeypatch):
    monkeypatch.setenv("REFYN_MAX_API_REQUESTS", "2")

    async def run():
        running = asyncio.Event()
        release = asyncio.Event()
        processed = []

        async def app(scope, receive, send):
            processed.append(scope["path"])
            running.set()
            await release.wait()
            await PlainTextResponse("ok")(scope, receive, send)

        ingress = HostedIngress(app)

        async def request(path):
            messages = []

            async def send(message):
                messages.append(message)

            async def receive():
                return {"type": "http.disconnect"}

            await ingress(
                {"type": "http", "path": path, "method": "GET", "headers": []},
                receive,
                send,
            )
            return messages[0]["status"]

        first_path = API + "/datasets/a/analytics/summary"
        second_path = API + "/datasets/b/exports/data"
        first = asyncio.create_task(request(first_path))
        await running.wait()
        second = asyncio.create_task(request(second_path))
        await asyncio.sleep(0)
        assert processed == [first_path]
        assert await request(first_path) == 429
        release.set()
        assert await asyncio.gather(first, second) == [200, 200]
        assert processed == [first_path, second_path]

    asyncio.run(run())


def test_minute_budget_recovers(monkeypatch):
    budget = MinuteBudget(1)
    monkeypatch.setattr("app.ingress.monotonic", lambda: 0)
    budget.check()
    with pytest.raises(ImportErrorResponse, match="Too many attempts"):
        budget.check()
    monkeypatch.setattr("app.ingress.monotonic", lambda: 60)
    budget.check()
