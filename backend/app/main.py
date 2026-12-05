import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.health import router as health_router
from app.api.imports import router as import_router
from app.ingestion.schemas import ErrorDetail, ErrorResponse
from app.ingestion.store import isolated_store
from app.ingestion.validation import ImportErrorResponse


def create_app(root: Path | None = None) -> FastAPI:
    storage = (
        root
        if root is not None
        else Path(__file__).resolve().parents[2] / "runtime" / "ingestion"
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        with isolated_store(storage) as store:
            application.state.import_store = store

            async def cleanup() -> None:
                while True:
                    await asyncio.sleep(60)
                    await asyncio.to_thread(store.sweep)

            task = asyncio.create_task(cleanup())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    application = FastAPI(title="Refyn", version="0.1.0", lifespan=lifespan)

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

    application.include_router(health_router, prefix="/api/v1")
    application.include_router(import_router, prefix="/api/v1")
    return application


app = create_app()
