import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from starlette.staticfiles import StaticFiles

from app.profile import hosted

WORKSPACE_ROUTES = (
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


def serve_frontend(app: FastAPI, directory: Path) -> None:
    index = (directory / "index.html").read_text(encoding="utf-8")

    async def frontend(request: Request) -> HTMLResponse:
        page = index
        if hosted():
            limits = request.app.state.import_store.limits
            config = json.dumps(
                {
                    "upload": limits.upload,
                    "rows": limits.rows,
                    "columns": limits.columns,
                    "cells": limits.cells,
                }
            )
            page = page.replace(
                "</head>",
                f"<meta name=\"refyn-hosted\" content='{config}' /></head>",
                1,
            )
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    paths = ("/", "/workspace", *(f"/workspace/{route}" for route in WORKSPACE_ROUTES))
    if not hosted():
        paths += ("/workspace/sql",)
    for path in paths:
        app.add_api_route(
            path, frontend, methods=["GET", "HEAD"], include_in_schema=False
        )
        if path != "/":
            app.add_api_route(
                path + "/", frontend, methods=["GET", "HEAD"], include_in_schema=False
            )

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(directory / "favicon.ico", media_type="image/x-icon")

    for name in ("assets", "fonts"):
        app.mount(f"/{name}", StaticFiles(directory=directory / name), name=name)
