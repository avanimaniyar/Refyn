from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.imports import json_request, owner_token, read_json, require_mutation
from app.exploration.schemas import Identity
from app.ingestion.schemas import ErrorResponse
from app.ingestion.validation import ImportErrorResponse
from app.transformations.schemas import (
    Applied,
    Operations,
    PreviewAction,
    PreviewRequest,
    TransformationPreview,
)
from app.transformations.service import Transformations

router = APIRouter(
    prefix="/transformations",
    responses={
        status: {"model": ErrorResponse}
        for status in (401, 403, 404, 409, 413, 422, 429, 500)
    },
)


def service(request: Request, response: Response) -> Transformations:
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.transformations


async def mutation[T: PreviewRequest | PreviewAction](
    request: Request, model: type[T]
) -> T:
    require_mutation(request)
    try:
        return await read_json(request, model)
    except ImportErrorResponse as exc:
        if exc.code == "INVALID_OPTIONS":
            raise ImportErrorResponse(
                422, "INVALID_REQUEST", "Check the transformation request fields."
            ) from exc
        raise


@router.get("/operations", response_model=Operations)
def operations(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
):
    return service(request, response).operations(
        owner_token(request), dataset_id, version_id
    )


@router.get("/preview", response_model=TransformationPreview | None)
def current(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
):
    return service(request, response).current(
        owner_token(request), dataset_id, version_id
    )


@router.post(
    "/preview",
    response_model=TransformationPreview,
    openapi_extra=json_request(PreviewRequest),
)
async def preview(request: Request, response: Response):
    body = await mutation(request, PreviewRequest)
    return await run_in_threadpool(
        service(request, response).preview, owner_token(request), body
    )


@router.post(
    "/apply", response_model=Applied, openapi_extra=json_request(PreviewAction)
)
async def apply(request: Request, response: Response):
    body = await mutation(request, PreviewAction)
    return await run_in_threadpool(
        service(request, response).apply, owner_token(request), body
    )


@router.post("/discard", status_code=204, openapi_extra=json_request(PreviewAction))
async def discard(request: Request, response: Response):
    body = await mutation(request, PreviewAction)
    await run_in_threadpool(
        service(request, response).discard, owner_token(request), body
    )
