import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.analytics import router as analytics_router
from app.api.assessments import router as assessment_router
from app.api.datasets import router as datasets_router
from app.api.exploration import router as exploration_router
from app.api.exports import router as exports_router
from app.api.health import router as health_router
from app.api.history import router as history_router
from app.api.imports import router as import_router
from app.api.quality import router as quality_router
from app.api.sql import router as sql_router
from app.api.transformations import router as transformation_router
from app.exploration.service import DatasetReads
from app.frontend import serve_frontend
from app.ingestion.schemas import ErrorDetail, ErrorResponse
from app.ingestion.store import Clock, isolated_store, utc_now
from app.ingestion.validation import ImportErrorResponse
from app.ingress import HostedIngress
from app.profile import hosted
from app.transformations.service import Transformations


def create_app(root: Path | None = None, *, clock: Clock = utc_now) -> FastAPI:
    configured_root = os.environ.get("REFYN_STORAGE_ROOT")
    storage = (
        root
        if root is not None
        else (
            Path(configured_root)
            if configured_root
            else Path(__file__).resolve().parents[2] / "runtime" / "ingestion"
        )
    )
    hide_docs = hosted() or os.environ.get("REFYN_HIDE_API_DOCS") == "1"
    hosts = [
        host.strip()
        for host in os.environ.get("REFYN_TRUSTED_HOSTS", "").split(",")
        if host.strip()
    ]

    frontend_dist = os.environ.get("REFYN_FRONTEND_DIST")
    if hosted():
        if hostname := os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
            hosts.append(hostname)
        if not hosts or any("*" in host for host in hosts):
            raise ValueError("Hosted Refyn requires explicit trusted hostnames")
        if not frontend_dist:
            raise ValueError("Hosted Refyn requires REFYN_FRONTEND_DIST")

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        with isolated_store(storage, clock) as store:
            application.state.import_store = store
            application.state.dataset_reads = DatasetReads(store)
            application.state.transformations = Transformations(
                store, application.state.dataset_reads
            )

            stopping = asyncio.Event()

            async def cleanup() -> None:
                while not stopping.is_set():
                    try:
                        await asyncio.wait_for(
                            stopping.wait(), timeout=store.limits.cleanup_seconds
                        )
                    except TimeoutError:
                        await asyncio.to_thread(store.sweep)

            task = asyncio.create_task(cleanup())
            try:
                yield
            finally:
                stopping.set()
                await task

    application = FastAPI(
        title="Refyn",
        version="0.1.0",
        lifespan=lifespan,
        redirect_slashes=not hosted(),
        docs_url=None if hide_docs else "/docs",
        redoc_url=None if hide_docs else "/redoc",
        openapi_url=None if hide_docs else "/openapi.json",
    )
    if hosted():
        application.add_middleware(HostedIngress)
    if hosts:
        application.add_middleware(
            TrustedHostMiddleware, allowed_hosts=hosts, www_redirect=False
        )

    @application.exception_handler(ImportErrorResponse)
    async def import_error(_: Request, exc: ImportErrorResponse) -> JSONResponse:
        error = ErrorResponse(
            error=ErrorDetail(code=exc.code, message=str(exc), details=exc.details)
        )
        return JSONResponse(
            error.model_dump(),
            status_code=exc.status,
            headers={"Cache-Control": "no-store"},
        )

    @application.exception_handler(RequestValidationError)
    async def query_error(request: Request, _: RequestValidationError) -> JSONResponse:
        return await import_error(
            request,
            ImportErrorResponse(
                422, "INVALID_REQUEST", "Check the request fields and try again."
            ),
        )

    @application.exception_handler(OSError)
    async def storage_error(_: Request, exc: OSError) -> JSONResponse:
        return await import_error(
            _,
            ImportErrorResponse(
                500,
                "STORAGE_UNAVAILABLE",
                "Temporary workspace storage is unavailable. Try again.",
            ),
        )

    if not hosted():
        application.include_router(sql_router, prefix="/api/v1")
    application.include_router(health_router, prefix="/api/v1")
    application.include_router(datasets_router, prefix="/api/v1")
    application.include_router(import_router, prefix="/api/v1")
    application.include_router(exploration_router, prefix="/api/v1")
    application.include_router(quality_router, prefix="/api/v1")
    application.include_router(history_router, prefix="/api/v1")
    application.include_router(assessment_router, prefix="/api/v1")
    application.include_router(analytics_router, prefix="/api/v1")
    application.include_router(exports_router, prefix="/api/v1")
    application.include_router(transformation_router, prefix="/api/v1")
    if frontend_dist:
        serve_frontend(application, Path(frontend_dist))
    return application


app = create_app()
