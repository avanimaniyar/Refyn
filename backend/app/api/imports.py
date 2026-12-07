import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import contextmanager
from threading import BoundedSemaphore

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ValidationError
from python_multipart.multipart import parse_options_header
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from app.ingestion.samples import SAMPLES, sample_bytes
from app.ingestion.schemas import (
    ActiveDataset,
    ConfirmImport,
    Dataset,
    ErrorResponse,
    ImportOptions,
    Preview,
    Sample,
)
from app.ingestion.store import ImportStore
from app.ingestion.validation import ImportErrorResponse
from app.profile import hosted

router = APIRouter(
    responses={
        status: {"model": ErrorResponse}
        for status in (400, 401, 403, 404, 408, 409, 413, 415, 422, 429, 500)
    }
)
COOKIE = "refyn_import"
FORM_LIMIT = 4096
PARSE_SLOTS = BoundedSemaphore(2)


def import_store(request: Request) -> ImportStore:
    return request.app.state.import_store


def owner_token(request: Request) -> str | None:
    return request.cookies.get(COOKIE)


def require_mutation(request: Request) -> None:
    # Cross-origin scripts cannot send this header without a CORS grant.
    if (
        request.headers.get("x-refyn-import") != "1"
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        raise ImportErrorResponse(
            403, "ORIGIN_REQUIRED", "Start this action from the Refyn workspace."
        )


@contextmanager
def parse_slot():
    if not PARSE_SLOTS.acquire(blocking=False):
        raise ImportErrorResponse(
            429, "IMPORT_BUSY", "Refyn is processing other imports. Try again shortly."
        )
    try:
        yield
    finally:
        PARSE_SLOTS.release()


async def bounded_stream(request: Request, cap: int) -> AsyncIterator[bytes]:
    length = request.headers.get("content-length")
    if length is not None and (
        not length.isascii() or not length.isdecimal() or len(length) > 16
    ):
        raise ImportErrorResponse(
            400, "INVALID_LENGTH", "The request length is invalid."
        )
    if length is not None and int(length) > cap:
        raise ImportErrorResponse(
            413, "UPLOAD_LIMIT", "The request exceeds the size limit.", max_bytes=cap
        )
    size = 0
    deadline = asyncio.get_running_loop().time() + 30
    stream = request.stream()
    while True:
        try:
            async with asyncio.timeout_at(deadline):
                chunk = await anext(stream)
        except StopAsyncIteration:
            return
        except TimeoutError as exc:
            raise ImportErrorResponse(
                408, "UPLOAD_TIMEOUT", "The upload took too long. Try again."
            ) from exc
        except ClientDisconnect as exc:
            raise ImportErrorResponse(
                400, "UPLOAD_INTERRUPTED", "The upload was interrupted. Try again."
            ) from exc
        size += len(chunk)
        if size > cap:
            raise ImportErrorResponse(
                413,
                "UPLOAD_LIMIT",
                "The request exceeds the size limit.",
                max_bytes=cap,
            )
        yield chunk


class BoundedMultipart(MultiPartParser):
    def __init__(self, request: Request, cap: int):
        super().__init__(
            request.headers,
            bounded_stream(request, cap + 16_384),
            max_files=1,
            max_fields=1,
            max_part_size=FORM_LIMIT,
        )
        self.file_cap = cap
        # Under the upload limit and two parse slots this stays on the bounded request buffer.
        self.spool_max_size = cap + 1
        self.file_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current_part.file is not None:
            self.file_bytes += end - start
            if self.file_bytes > self.file_cap:
                raise ImportErrorResponse(
                    413,
                    "UPLOAD_LIMIT",
                    "The file exceeds the upload limit.",
                    max_bytes=self.file_cap,
                )
        super().on_part_data(data, start, end)


def parse_options[T: BaseModel](model: type[T], data: bytes | str) -> T:
    try:
        return model.model_validate_json(data)
    except ValidationError as exc:
        raise ImportErrorResponse(
            422, "INVALID_OPTIONS", "Check the import settings and try again."
        ) from exc


async def read_json[T: BaseModel](
    request: Request, model: type[T], *, cap: int = FORM_LIMIT
) -> T:
    mime, _ = parse_options_header(request.headers.get("content-type", ""))
    if mime != b"application/json":
        raise ImportErrorResponse(415, "CONTENT_TYPE", "Send import settings as JSON.")
    raw = bytearray()
    async for chunk in bounded_stream(request, cap):
        raw.extend(chunk)
    return parse_options(model, bytes(raw))


def json_request(model: type[BaseModel]) -> dict:
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": model.model_json_schema()}},
        }
    }


def secure_cookie(request: Request) -> bool:
    return (
        hosted()
        or request.url.scheme == "https"
        or os.environ.get("REFYN_SECURE_COOKIE") == "1"
    )


@router.post("/sessions", response_model=ActiveDataset)
def create_session(request: Request, response: Response) -> ActiveDataset:
    require_mutation(request)
    store = import_store(request)
    token = store.session(owner_token(request))
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="strict",
        secure=secure_cookie(request),
        path="/api/v1",
    )
    response.headers["Cache-Control"] = "no-store"
    return store.current(token)


@router.get("/sessions/current", response_model=ActiveDataset)
def current_session(request: Request, response: Response) -> ActiveDataset:
    response.headers["Cache-Control"] = "no-store"
    return import_store(request).current(owner_token(request))


@router.delete("/sessions/current", status_code=204)
def end_session(request: Request) -> Response:
    require_mutation(request)
    import_store(request).end(owner_token(request))
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(
        COOKIE,
        path="/api/v1",
        httponly=True,
        samesite="strict",
        secure=secure_cookie(request),
    )
    return response


UPLOAD_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "options": {
                            "type": "string",
                            "description": "JSON-encoded ImportOptions",
                        },
                    },
                }
            }
        },
    },
}


@router.post(
    "/datasets/import/preview", response_model=Preview, openapi_extra=UPLOAD_SCHEMA
)
async def upload_preview(request: Request, response: Response) -> Preview:
    require_mutation(request)
    store = import_store(request)
    token = owner_token(request)
    with store.lock:
        store.sweep()
        store.owned(token)
    mime, _ = parse_options_header(request.headers.get("content-type", ""))
    if mime != b"multipart/form-data":
        raise ImportErrorResponse(
            415, "CONTENT_TYPE", "Send the file as multipart form data."
        )
    response.headers["Cache-Control"] = "no-store"
    with parse_slot():
        try:
            form = await BoundedMultipart(request, store.limits.upload).parse()
        except MultiPartException as exc:
            raise ImportErrorResponse(
                400, "INVALID_UPLOAD", "Send one file and optional import settings."
            ) from exc
        try:
            file = form.get("file")
            options = form.get("options", "{}")
            if (
                not isinstance(file, UploadFile)
                or not isinstance(options, str)
                or set(form) - {"file", "options"}
            ):
                raise ImportErrorResponse(
                    400, "INVALID_UPLOAD", "Send one file and optional import settings."
                )
            settings = parse_options(ImportOptions, options)
            return await run_in_threadpool(
                store.stage, token, file.filename or "", await file.read(), settings
            )
        finally:
            await form.close()


@router.patch(
    "/datasets/import/preview/{staged_id}",
    response_model=Preview,
    openapi_extra=json_request(ImportOptions),
)
async def configure_preview(
    staged_id: str, request: Request, response: Response
) -> Preview:
    require_mutation(request)
    response.headers["Cache-Control"] = "no-store"
    with parse_slot():
        options = await read_json(request, ImportOptions)
        return await run_in_threadpool(
            import_store(request).configure, owner_token(request), staged_id, options
        )


@router.delete("/datasets/import/preview/{staged_id}", status_code=204)
def cancel_preview(staged_id: str, request: Request) -> Response:
    require_mutation(request)
    import_store(request).cancel(owner_token(request), staged_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/datasets/import/confirm",
    response_model=Dataset,
    openapi_extra=json_request(ConfirmImport),
)
async def confirm(request: Request, response: Response) -> Dataset:
    require_mutation(request)
    options = await read_json(request, ConfirmImport)
    response.headers["Cache-Control"] = "no-store"
    return await run_in_threadpool(
        import_store(request).confirm, owner_token(request), options
    )


@router.get("/datasets/samples", response_model=list[Sample])
def samples() -> list[Sample]:
    return list(SAMPLES.values())


def require_sample(sample_id: str) -> Sample:
    if sample_id not in SAMPLES:
        raise ImportErrorResponse(
            404, "SAMPLE_NOT_FOUND", "This sample dataset does not exist."
        )
    return SAMPLES[sample_id]


@router.get("/datasets/samples/{sample_id}/download")
def download_sample(sample_id: str) -> Response:
    sample = require_sample(sample_id)
    return Response(
        sample_bytes(sample.id),
        media_type={"csv": "text/csv", "json": "application/json"}[sample.format],
        headers={"Content-Disposition": f'attachment; filename="{sample.filename}"'},
    )


@router.post("/datasets/samples/{sample_id}", response_model=Preview)
def preview_sample(sample_id: str, request: Request, response: Response) -> Preview:
    require_mutation(request)
    sample = require_sample(sample_id)
    response.headers["Cache-Control"] = "no-store"
    with parse_slot():
        return import_store(request).stage(
            owner_token(request),
            sample.filename,
            sample_bytes(sample_id),
            ImportOptions(),
        )


@router.get("/datasets/{dataset_id}", response_model=Dataset)
def dataset_metadata(dataset_id: str, request: Request, response: Response) -> Dataset:
    response.headers["Cache-Control"] = "no-store"
    return import_store(request).dataset_metadata(owner_token(request), dataset_id)
