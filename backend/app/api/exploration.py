from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.imports import json_request, owner_token, read_json
from app.exploration.schemas import (
    ColumnProfile,
    DatasetProfile,
    DisplayValue,
    Identity,
    PagingQuery,
    RowsPage,
    RowsQuery,
)
from app.exploration.service import DatasetReads
from app.ingestion.schemas import ErrorResponse
from app.ingestion.validation import ImportErrorResponse

router = APIRouter(
    responses={status: {"model": ErrorResponse} for status in (401, 404, 409, 422, 429)}
)


def reads(request: Request, response: Response) -> DatasetReads:
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.dataset_reads


@router.get("/datasets/{dataset_id}/profile", response_model=DatasetProfile)
def profile(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
) -> DatasetProfile:
    return (
        reads(request, response)
        .profile(owner_token(request), dataset_id, version_id)
        .summary
    )


@router.get(
    "/datasets/{dataset_id}/profile/columns/{column_id}", response_model=ColumnProfile
)
def column(
    dataset_id: Identity,
    version_id: Identity,
    column_id: Identity,
    request: Request,
    response: Response,
) -> ColumnProfile:
    return reads(request, response).column(
        owner_token(request), dataset_id, version_id, column_id
    )


@router.get("/datasets/{dataset_id}/rows", response_model=RowsPage)
def rows(
    dataset_id: Identity,
    query: Annotated[PagingQuery, Query()],
    request: Request,
    response: Response,
) -> RowsPage:
    return reads(request, response).rows(
        owner_token(request), dataset_id, RowsQuery(**query.model_dump())
    )


@router.post(
    "/datasets/{dataset_id}/rows/query",
    response_model=RowsPage,
    openapi_extra=json_request(RowsQuery),
)
async def query_rows(
    dataset_id: Identity, request: Request, response: Response
) -> RowsPage:
    try:
        query = await read_json(request, RowsQuery)
    except ImportErrorResponse as exc:
        if exc.code == "INVALID_OPTIONS":
            raise ImportErrorResponse(
                422, "INVALID_QUERY", "Check the Explorer filters and pagination."
            ) from exc
        raise
    return await run_in_threadpool(
        reads(request, response).rows, owner_token(request), dataset_id, query
    )


@router.get(
    "/datasets/{dataset_id}/rows/{row_id}/cells/{column_id}",
    response_model=DisplayValue,
)
def cell(
    dataset_id: Identity,
    version_id: Identity,
    row_id: Identity,
    column_id: Identity,
    request: Request,
    response: Response,
) -> DisplayValue:
    return reads(request, response).cell(
        owner_token(request), dataset_id, version_id, row_id, column_id
    )
