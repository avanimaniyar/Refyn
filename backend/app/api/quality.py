from fastapi import APIRouter, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.analytics import select, snapshot_read
from app.api.exploration import reads
from app.api.imports import owner_token, read_json, require_mutation
from app.exploration.schemas import Identity
from app.ingestion.schemas import ErrorResponse
from app.ingestion.validation import ImportErrorResponse
from app.quality.checks import Rule, clusters, validate_rule
from app.quality.schemas import (
    Assessment,
    IssueDetail,
    Method,
    Outliers,
    Recommendations,
)

router = APIRouter(
    responses={status: {"model": ErrorResponse} for status in (401, 404, 409, 422, 429)}
)


def quality(request: Request, response: Response, dataset_id: str, version_id: str):
    return reads(request, response).quality(
        owner_token(request), dataset_id, version_id
    )


@router.get("/datasets/{dataset_id}/quality", response_model=Assessment)
def assessment(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
):
    return quality(request, response, dataset_id, version_id).assessment


@router.get(
    "/datasets/{dataset_id}/quality/issues/{issue_id}", response_model=IssueDetail
)
def issue(
    dataset_id: Identity,
    version_id: Identity,
    issue_id: Identity,
    request: Request,
    response: Response,
):
    result = quality(request, response, dataset_id, version_id)
    finding = next(
        (item for item in result.assessment.issues if item.id == issue_id), None
    )
    if finding is None:
        raise ImportErrorResponse(
            404, "ISSUE_NOT_FOUND", "This issue is unavailable in the active version."
        )
    return IssueDetail(
        dataset_id=dataset_id,
        version_id=version_id,
        issue=finding,
        examples=result.examples[issue_id],
        recommendations=[result.recommendations[issue_id]],
    )


@router.get("/datasets/{dataset_id}/recommendations", response_model=Recommendations)
def recommendations(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
):
    result = quality(request, response, dataset_id, version_id)
    return Recommendations(
        dataset_id=dataset_id,
        version_id=version_id,
        recommendations=[
            result.recommendations[item.id] for item in result.assessment.issues
        ],
    )


@router.get("/datasets/{dataset_id}/quality/outliers", response_model=Outliers)
def outliers(
    dataset_id: Identity,
    version_id: Identity,
    method: Method,
    request: Request,
    response: Response,
):
    result = quality(request, response, dataset_id, version_id)
    return Outliers(
        dataset_id=dataset_id,
        version_id=version_id,
        method=method,
        columns=[column for column in result.outliers if column.method == method],
    )


@router.get("/datasets/{dataset_id}/quality/clusters")
def candidates(
    request: Request,
    response: Response,
    dataset_id: Identity,
    version_id: Identity,
    column_id: Identity,
    threshold: float = Query(0.85, ge=0.6, le=1),
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id, raw=True
    ) as (snap, cols, _):
        i, _ = select(cols, column_id, {"text", "categorical", "mixed"})
        return {
            "dataset_id": dataset_id,
            "version_id": version_id,
            **clusters(snap, cols, i, threshold),
        }


@router.post("/datasets/{dataset_id}/quality/validate")
async def validate(
    request: Request,
    response: Response,
    dataset_id: Identity,
    version_id: Identity,
    page: int = Query(1, ge=1, le=10000),
):
    require_mutation(request)
    rule = await read_json(request, Rule, cap=32768)
    service = reads(request, response)
    token = owner_token(request)

    def calculate():
        with snapshot_read(service, token, dataset_id, version_id, raw=True) as (
            snap,
            cols,
            _,
        ):
            return {
                "dataset_id": dataset_id,
                "version_id": version_id,
                **validate_rule(rule, snap, cols, page),
            }

    return await run_in_threadpool(calculate)
