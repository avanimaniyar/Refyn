from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.analytics.distributions import categories, distribution
from app.analytics.insights import observations
from app.analytics.relationships import matrix, numerical_arrays, scatter
from app.analytics.schemas import (
    CATEGORY_TYPES,
    MAX_BINS,
    MAX_CATEGORIES,
    MAX_MATRIX,
    MAX_SCATTER,
    Aggregation,
    AnalyticsLimits,
    Categorical,
    CategoryOrder,
    Distribution,
    Insights,
    Interval,
    Matrix,
    Scatter,
    Series,
    Summary,
)
from app.analytics.series import series
from app.api.exploration import reads
from app.api.imports import owner_token
from app.exploration.missingness import analytical_snapshot
from app.exploration.profiling import Profile
from app.exploration.schemas import ExplorerColumn, Identity
from app.exploration.service import DatasetReads, schema
from app.exploration.values import NUMERICAL, TEMPORAL
from app.ingestion.validation import ImportErrorResponse
from app.storage.snapshots import Snapshot

router = APIRouter(prefix="/datasets/{dataset_id}/analytics")


@contextmanager
def snapshot_read(
    service: DatasetReads,
    token: str | None,
    dataset_id: str,
    version_id: str,
) -> Iterator[tuple[Snapshot, list[ExplorerColumn], Profile | None]]:
    store = service.store
    store.active_metadata(token, dataset_id, version_id)
    with service.expensive():
        dataset, snapshot, _ = store.read_active(token, dataset_id, version_id)
        with store.lock:
            cached = service.cache.get((dataset_id, version_id))
        columns = (
            [detail.column for detail in cached.columns.values()]
            if cached
            else schema(dataset, snapshot)
        )
        yield analytical_snapshot(snapshot, columns), columns, cached
        store.active_metadata(token, dataset_id, version_id)


def select(
    columns: list[ExplorerColumn], identity: str, kinds: set[str]
) -> tuple[int, ExplorerColumn]:
    for index, column in enumerate(columns):
        if column.id == identity:
            if column.logical_type in kinds:
                return index, ExplorerColumn.model_validate(column.model_dump())
            raise ImportErrorResponse(
                422, "ANALYTICS_TYPE", "Choose a column with a compatible logical type."
            )
    raise ImportErrorResponse(
        404, "COLUMN_NOT_FOUND", "This column is unavailable in the active version."
    )


@router.get("/summary", response_model=Summary)
def summary(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
):
    service = reads(request, response)
    profile = service.profile(owner_token(request), dataset_id, version_id)
    limits = service.store.limits
    return Summary(
        dataset_id=dataset_id,
        version_id=version_id,
        total_rows=profile.summary.rows,
        columns=list(profile.columns.values()),
        limits=AnalyticsLimits(
            matrix_columns=limits.analytics_matrix_columns,
            scatter_points=limits.analytics_scatter_points,
        ),
    )


@router.get("/distribution", response_model=Distribution)
def numeric_distribution(
    dataset_id: Identity,
    version_id: Identity,
    column_id: Identity,
    request: Request,
    response: Response,
    bins: Annotated[int, Query(ge=1, le=MAX_BINS)] = 16,
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id
    ) as (snapshot, columns, cached):
        index, column = select(columns, column_id, NUMERICAL)
        coverage, histogram, box = distribution(
            snapshot,
            index,
            column_id,
            bins,
            cached.columns[column_id].numeric if cached else None,
        )
        return Distribution(
            dataset_id=dataset_id,
            version_id=version_id,
            column=column,
            coverage=coverage,
            bins=histogram,
            box=box,
        )


@router.get("/categories", response_model=Categorical)
def categorical(
    dataset_id: Identity,
    version_id: Identity,
    column_id: Identity,
    request: Request,
    response: Response,
    top: Annotated[int, Query(ge=1, le=MAX_CATEGORIES)] = 10,
    order: CategoryOrder = "frequency",
    include_missing: bool = False,
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id
    ) as (snapshot, columns, _):
        index, column = select(columns, column_id, CATEGORY_TYPES)
        result, distinct, missing, denominator, omitted = categories(
            (row.values[index] for row in snapshot.rows),
            top,
            order,
            include_missing,
        )
        return Categorical(
            dataset_id=dataset_id,
            version_id=version_id,
            column=column,
            categories=result,
            total=len(snapshot.rows),
            distinct=distinct,
            missing=missing,
            denominator=denominator,
            omitted_distinct=omitted,
        )


@router.get("/scatter", response_model=Scatter)
def pairs(
    dataset_id: Identity,
    version_id: Identity,
    x: Identity,
    y: Identity,
    request: Request,
    response: Response,
    group: Identity | None = None,
    limit: Annotated[int | None, Query(ge=1, le=MAX_SCATTER)] = None,
):
    service = reads(request, response)
    with snapshot_read(service, owner_token(request), dataset_id, version_id) as (
        snapshot,
        columns,
        _,
    ):
        maximum = service.store.limits.analytics_scatter_points
        if limit is not None and limit > maximum:
            raise ImportErrorResponse(
                422,
                "SCATTER_LIMIT",
                "Choose a smaller point limit.",
                max_points=maximum,
            )
        x_index, x_column = select(columns, x, NUMERICAL)
        y_index, y_column = select(columns, y, NUMERICAL)
        group_index, group_column = (
            select(columns, group, CATEGORY_TYPES) if group else (None, None)
        )
        points, groups, sampled, coverage = scatter(
            snapshot, x_index, y_index, group_index, limit or maximum
        )
        return Scatter(
            dataset_id=dataset_id,
            version_id=version_id,
            x=x_column,
            y=y_column,
            group_column=group_column,
            points=points,
            groups=groups,
            sampled=sampled,
            coverage=coverage,
        )


@router.get("/correlation", response_model=Matrix)
def correlations(
    dataset_id: Identity,
    version_id: Identity,
    request: Request,
    response: Response,
    column_ids: Annotated[list[Identity], Query(min_length=2, max_length=MAX_MATRIX)],
):
    service = reads(request, response)
    with snapshot_read(service, owner_token(request), dataset_id, version_id) as (
        snapshot,
        columns,
        _,
    ):
        maximum = service.store.limits.analytics_matrix_columns
        if len(set(column_ids)) != len(column_ids) or len(column_ids) > maximum:
            raise ImportErrorResponse(
                422,
                "MATRIX_LIMIT",
                "Choose distinct matrix columns within the limit.",
                max_columns=maximum,
            )
        selected = [select(columns, column, NUMERICAL) for column in column_ids]
        cells = matrix(numerical_arrays(snapshot, [index for index, _ in selected]))
        return Matrix(
            dataset_id=dataset_id,
            version_id=version_id,
            columns=[column for _, column in selected],
            cells=cells,
        )


@router.get("/time-series", response_model=Series)
def time_series(
    dataset_id: Identity,
    version_id: Identity,
    date_column: Identity,
    request: Request,
    response: Response,
    measure: Identity | None = None,
    interval: Interval = "monthly",
    aggregation: Aggregation = "count",
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id
    ) as (snapshot, columns, _):
        if (aggregation == "count") != (measure is None):
            raise ImportErrorResponse(
                422,
                "SERIES_MEASURE",
                "Choose a numerical measure only for a value aggregation.",
            )
        index, column = select(columns, date_column, TEMPORAL)
        measure_index, measure_column = (
            select(columns, measure, NUMERICAL) if measure else (None, None)
        )
        periods, dates, measures, timezone = series(
            snapshot,
            index,
            column.logical_type,
            measure_index,
            interval,
            aggregation,
        )
        return Series(
            dataset_id=dataset_id,
            version_id=version_id,
            date_column=column,
            measure=measure_column,
            date_coverage=dates,
            measure_coverage=measures,
            timezone=timezone,
            interval=interval,
            aggregation=aggregation,
            periods=periods,
            unavailable_periods=sum(period.value is None for period in periods),
        )


@router.get("/insights", response_model=Insights)
def insights(
    dataset_id: Identity, version_id: Identity, request: Request, response: Response
):
    service = reads(request, response)
    token = owner_token(request)
    quality = service.quality(token, dataset_id, version_id)
    profile = service.profile(token, dataset_id, version_id)
    profile_columns = list(profile.columns.values())
    numerical = [
        (i, detail)
        for i, detail in enumerate(profile_columns)
        if detail.numeric is not None
    ]
    chosen = numerical[: min(6, service.store.limits.analytics_matrix_columns)]
    relationships = []
    if len(chosen) > 1:
        with snapshot_read(service, token, dataset_id, version_id) as (snapshot, _, _):
            cells = matrix(numerical_arrays(snapshot, [i for i, _ in chosen]))
            relationships = [
                (left, right, cells[i][j])
                for i, (_, left) in enumerate(chosen)
                for j, (_, right) in enumerate(chosen[:i])
            ]
    items, omitted = observations(profile_columns, quality.outliers, relationships)
    service.store.active_metadata(token, dataset_id, version_id)
    return Insights(
        dataset_id=dataset_id,
        version_id=version_id,
        items=items,
        correlation_columns=len(chosen),
        numerical_columns=len(numerical),
        omitted_insights=omitted,
    )
