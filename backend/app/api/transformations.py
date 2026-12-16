from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.imports import json_request, owner_token, read_json, require_mutation
from app.exploration.schemas import Identity
from app.ingestion.schemas import ErrorResponse
from app.ingestion.validation import ImportErrorResponse
from app.transformations.inspection import inspect_values
from app.transformations.schemas import (
    Applied,
    Inspection,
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
        return await read_json(request, model, cap=64 * 1024)
    except ImportErrorResponse as exc:
        if exc.code == "INVALID_OPTIONS":
            raise ImportErrorResponse(
                422, "INVALID_REQUEST", "Check the transformation request fields."
            ) from exc
        raise


@router.get("/values", response_model=Inspection)
def values(
    dataset_id: Identity,
    version_id: Identity,
    column_id: Identity,
    kind: Literal["categories", "mode", "iqr", "zscore"],
    request: Request,
    response: Response,
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
):
    return inspect_values(
        service(request, response).reads,
        owner_token(request),
        dataset_id,
        version_id,
        column_id,
        kind,
        page,
    )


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


@router.get("/workflow")
def portable(
    dataset_id: Identity,
    version_id: Identity,
    request: Request,
    response: Response,
    artifact: Literal["project", "script", "notebook"] = "project",
):
    from app.exports.pandas_code import generate, unsupported_steps
    from app.exports.recipes import package
    from app.transformations.pipeline import parse_recipe

    svc = service(request, response)
    with svc.reads.expensive(profile=True):
        dataset, project = package(svc, owner_token(request), dataset_id, version_id)
        recipe = parse_recipe(project)
        issues = unsupported_steps(dataset, recipe)
        if dataset.lineage:
            issues.append(
                "Derived input required. Recipes start after the relation. Pandas generation and exact replay are unavailable."
            )
            project["lineage"] = dataset.lineage
            project["recipe"]["derived_input"] = dataset.lineage
        if artifact == "project":
            return {"project": project, "unsupported": issues}
        if issues:
            raise ImportErrorResponse(
                422, "CODE_UNSUPPORTED", "This workflow cannot be translated to Pandas."
            )
        return {"content": generate(dataset, recipe, artifact == "notebook")}


@router.post("/compatibility")
async def compatibility(request: Request, response: Response):
    from app.exploration.service import schema
    from app.transformations.pipeline import assess, parse_recipe

    require_mutation(request)
    body = await read_json(request, PreviewRequest, cap=530000)
    recipe = parse_recipe(body.parameters)
    if len(recipe.model_dump_json().encode()) > 60000:
        raise ImportErrorResponse(413, "RECIPE_LIMIT", "Recipe exceeds 60 KB.")
    svc = service(request, response)
    token = owner_token(request)

    def check():
        with svc.reads.expensive(profile=True):
            data = svc.store.active_metadata(token, body.dataset_id, body.version_id)
            original, snap, _ = svc.store.read_active(
                token, body.dataset_id, data.initial_version_id, historical=True
            )
            result = assess(recipe, snap, schema(original, snap), svc.store.limits)
            svc.store.active_metadata(token, body.dataset_id, body.version_id)
            return {**result, "recipe": recipe}

    return await run_in_threadpool(check)
