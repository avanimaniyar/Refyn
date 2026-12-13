from typing import Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.exploration import reads
from app.api.imports import json_request, owner_token, read_json, require_mutation
from app.exploration.schemas import Identity, RowsPage, RowsQuery
from app.exploration.service import DatasetReads, schema
from app.ingestion.schemas import Dataset, Version
from app.ingestion.validation import ImportErrorResponse
from app.quality.schemas import Assessment, Dimension
from app.storage.versions import VersionRecord
from app.transformations.comparison import compare
from app.transformations.schemas import ChangeExample, Changes, TargetRequest
from app.transformations.service import check_idle, check_version

router = APIRouter(prefix="/datasets/{dataset_id}/history")


class History(BaseModel):
    dataset: Dataset
    versions: list[Version]


class Navigate(TargetRequest):
    history_revision: int = Field(ge=0, strict=True)
    discard_preview_id: Identity | None = None


class Metrics(BaseModel):
    version: Version
    missing_cells: int
    physical_missing_cells: int
    policy_missing_cells: int
    missing_like: int
    duplicate_excess: int
    score: float | None
    dimensions: list[Dimension]
    confirmed_issues: int
    methodology_version: str

    @classmethod
    def summarize(cls, version: Version, assessment: Assessment):
        return cls(
            version=version,
            missing_cells=assessment.missing_cells,
            physical_missing_cells=assessment.physical_missing_cells,
            policy_missing_cells=assessment.policy_missing_cells,
            missing_like=assessment.missing_like,
            duplicate_excess=assessment.duplicate_excess,
            score=assessment.score,
            dimensions=assessment.dimensions,
            confirmed_issues=sum(issue.scores for issue in assessment.issues),
            methodology_version=assessment.methodology_version,
        )


class Example(ChangeExample):
    before_position: int | None = None
    after_position: int | None = None
    column_name: str | None = None


class Comparison(BaseModel):
    before: Metrics
    after: Metrics
    changes: Changes
    examples: list[Example]
    score_difference: float | None
    coverage_changed: bool


def coverage(side: Metrics):
    return side.methodology_version, {
        dimension.key: (
            dimension.applicable,
            dimension.effective_weight,
            frozenset(dimension.excluded_checks),
            {rule.id: rule.denominator for rule in dimension.rules},
        )
        for dimension in side.dimensions
    }


@router.get("", response_model=History)
def history(dataset_id: Identity, request: Request, response: Response):
    store = reads(request, response).store
    with store.lock:
        owner, _, manifest = store.owned_dataset(owner_token(request), dataset_id)
        return History(
            dataset=manifest.public(store.expires(owner)), versions=manifest.versions
        )


def navigate(
    service: DatasetReads,
    token: str | None,
    dataset_id: str,
    direction: str,
    body: Navigate,
):
    store = service.store
    with store.lock:
        owner, active, manifest = store.owned_dataset(token, dataset_id)
        check_version(manifest.active_id, body.version_id)
        if manifest.revision != body.history_revision:
            raise ImportErrorResponse(
                409,
                "STALE_HISTORY",
                "History changed. Review the active version and try again.",
            )
        check_idle(owner)
        position = manifest.cursor + (-1 if direction == "undo" else 1)
        if not 0 <= position < len(manifest.versions):
            raise ImportErrorResponse(
                409, "HISTORY_BOUNDARY", "There is no version in that direction."
            )
        candidate = owner.transformation
        pending_id = candidate.preview.preview_id if candidate else None
        if pending_id != body.discard_preview_id:
            if pending_id is None:
                raise ImportErrorResponse(
                    409,
                    "PREVIEW_CHANGED",
                    "The pending preview changed. Review the workspace and try again.",
                )
            raise ImportErrorResponse(
                409,
                "PENDING_PREVIEW",
                "Discard the pending preview before changing versions.",
                preview_id=pending_id,
            )
        updated = manifest.model_copy(
            update={
                "active_id": manifest.versions[position].id,
                "revision": manifest.revision + 1,
            }
        )
        store.versions.publish(owner.id, active.path, updated)
        store.clear_transformation(owner, "PREVIEW_DISCARDED")
        owner.last_activity = store.clock()
        return updated.public(store.expires(owner))


@router.post(
    "/{direction}", response_model=Dataset, openapi_extra=json_request(Navigate)
)
async def move(
    dataset_id: Identity,
    direction: Literal["undo", "redo"],
    request: Request,
    response: Response,
):
    require_mutation(request)
    body = await read_json(request, Navigate, cap=4096)
    if body.dataset_id != dataset_id:
        raise ImportErrorResponse(
            422, "INVALID_REQUEST", "The dataset references must match."
        )
    return await run_in_threadpool(
        navigate,
        reads(request, response),
        owner_token(request),
        dataset_id,
        direction,
        body,
    )


@router.get("/comparison", response_model=Comparison)
def comparison(
    dataset_id: Identity,
    request: Request,
    response: Response,
    before: Identity | None = None,
    after: Identity | None = None,
):
    service = reads(request, response)
    store = service.store
    token = owner_token(request)
    with store.lock:
        _, _, manifest = store.owned_dataset(token, dataset_id)
        before_id = manifest.version(before or manifest.original_id).id
        after_id = manifest.version(after or manifest.active_id).id
    first = service.quality(token, dataset_id, before_id, historical=True).assessment
    second = (
        first
        if before_id == after_id
        else service.quality(token, dataset_id, after_id, historical=True).assessment
    )
    with service.expensive():
        source, original, _ = store.read_active(
            token, dataset_id, before_id, historical=True
        )
        if before_id == after_id:
            destination, candidate = source, original
        else:
            destination, candidate, _ = store.read_active(
                token, dataset_id, after_id, historical=True
            )
        before_columns = schema(source, original)
        after_columns = (
            before_columns if candidate is original else schema(destination, candidate)
        )
        changes, evidence = compare(original, candidate, before_columns, after_columns)
        names = {column.id: column.name for column in before_columns + after_columns}
        row_ids = {item.row_id for item in evidence if item.row_id}
        old_positions = {
            row.id: i for i, row in enumerate(original.rows, 1) if row.id in row_ids
        }
        new_positions = {
            row.id: i for i, row in enumerate(candidate.rows, 1) if row.id in row_ids
        }
        examples = [
            Example(
                **item.model_dump(),
                before_position=old_positions.get(item.row_id),
                after_position=new_positions.get(item.row_id),
                column_name=names.get(item.column_id),
            )
            for item in evidence
        ]
    with store.lock:
        store.retained_metadata(token, dataset_id, before_id)
        store.retained_metadata(token, dataset_id, after_id)
    left = Metrics.summarize(source.active_version, first)
    right = Metrics.summarize(destination.active_version, second)
    return Comparison(
        before=left,
        after=right,
        changes=changes,
        examples=examples,
        score_difference=right.score - left.score
        if left.score is not None and right.score is not None
        else None,
        coverage_changed=coverage(left) != coverage(right),
    )


@router.get("/versions/{version_id}", response_model=VersionRecord)
def version_details(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
):
    store = reads(request, response).store
    with store.lock:
        _, active, manifest = store.owned_dataset(owner_token(request), dataset_id)
        version = manifest.version(version_id)
        return VersionRecord.model_validate_json(
            (active.path / "versions" / version.id / "version.json").read_bytes()
        )


@router.get("/versions/{version_id}/rows", response_model=RowsPage)
def version_rows(
    dataset_id: Identity,
    version_id: Identity,
    request: Request,
    response: Response,
    page: int = Query(1, ge=1, le=10000),
):
    query = RowsQuery(version_id=version_id, page=page, page_size=25)
    return reads(request, response).rows(
        owner_token(request), dataset_id, query, historical=True
    )
