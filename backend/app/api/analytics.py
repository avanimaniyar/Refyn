from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, Query, Request, Response

from app.analytics.advanced import association, flags, pair, robust, sensitivity
from app.analytics.diagnostics import missingness
from app.analytics.distributions import categories, distribution
from app.analytics.insights import observations
from app.analytics.relationships import matrix, numerical_arrays, scatter
from app.analytics.schemas import (
    CATEGORY_TYPES,
    MAX_BINS,
    MAX_CATEGORIES,
    MAX_INSIGHTS,
    MAX_MATRIX,
    MAX_SCATTER,
    Aggregation,
    AnalyticsLimits,
    Categorical,
    CategoryOrder,
    Distribution,
    Insight,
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
from app.exploration.values import NUMERICAL, TEMPORAL, missing
from app.ingestion.validation import ImportErrorResponse
from app.storage.snapshots import Snapshot

router = APIRouter(prefix="/datasets/{dataset_id}/analytics")


@contextmanager
def snapshot_read(
    service: DatasetReads,
    token: str | None,
    dataset_id: str,
    version_id: str,
    raw: bool = False,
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
        yield (
            (snapshot if raw else analytical_snapshot(snapshot, columns)),
            columns,
            cached,
        )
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
    method: Literal["pearson", "spearman", "kendall", "covariance"] = "pearson",
):
    service = reads(request, response)
    with snapshot_read(service, owner_token(request), dataset_id, version_id) as (
        snapshot,
        columns,
        _,
    ):
        maximum = service.store.limits.analytics_matrix_columns
        if method == "kendall":
            maximum = min(maximum, 4)
        if len(set(column_ids)) != len(column_ids) or len(column_ids) > maximum:
            raise ImportErrorResponse(
                422,
                "MATRIX_LIMIT",
                "Choose distinct matrix columns within the limit.",
                max_columns=maximum,
            )
        selected = [select(columns, column, NUMERICAL) for column in column_ids]
        arrays = numerical_arrays(snapshot, [index for index, _ in selected])
        lower = [
            [pair(a, b, method) for b in arrays[: i + 1]] for i, a in enumerate(arrays)
        ]
        cells = [
            [lower[max(i, j)][min(i, j)] for i in range(len(arrays))]
            for j in range(len(arrays))
        ]
        return Matrix(
            method=method,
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
    ranked = []
    gap_columns = [
        (i, c.column) for i, c in enumerate(profile_columns) if c.column.missing >= 3
    ][:12]
    if len(chosen) > 1 or len(gap_columns) > 1:
        with snapshot_read(service, token, dataset_id, version_id) as (snapshot, _, _):
            masks = [
                np.fromiter((missing(row.values[i]) for row in snapshot.rows), bool)
                for i, _ in gap_columns
            ]
            for i, (_, left_gap) in enumerate(gap_columns):
                for j, (_, right_gap) in enumerate(gap_columns[:i]):
                    joint = int(np.count_nonzero(masks[i] & masks[j]))
                    union = int(np.count_nonzero(masks[i] | masks[j]))
                    if joint >= 3 and joint / union >= 0.6:
                        ranked.append(
                            (
                                0.4 * joint / union,
                                joint,
                                Insight(
                                    rule="shared_gaps",
                                    columns=[left_gap, right_gap],
                                    observation="These columns often have gaps in the same rows.",
                                    evidence={
                                        "Shared gaps": joint,
                                        "Rows missing either": union,
                                        "Dataset rows": len(snapshot.rows),
                                    },
                                    limitation="At least 60% overlap among rows missing either value. This cannot identify the missingness mechanism.",
                                ),
                            )
                        )
            arrays = numerical_arrays(snapshot, [i for i, _ in chosen])
            cells = matrix(arrays)
            for i, (_, left) in enumerate(chosen):
                for j, (_, right) in enumerate(chosen[:i]):
                    full = cells[i][j]
                    if full.pairs < 20 or full.coefficient is None:
                        continue
                    x, y = arrays[i], arrays[j]
                    ok = np.isfinite(x) & np.isfinite(y)
                    a, b = x[ok], y[ok]
                    f, g = flags(a, "IQR"), flags(b, "IQR")
                    if f is None or g is None or not (f | g).any():
                        continue
                    keep = ~(f | g)
                    reduced = pair(a[keep], b[keep])
                    if reduced.pairs >= 20 and reduced.coefficient is not None:
                        delta = abs(reduced.coefficient - full.coefficient)
                        if delta >= 0.15:
                            ranked.append(
                                (
                                    delta,
                                    full.pairs,
                                    Insight(
                                        rule="sensitive",
                                        columns=[right.column, left.column],
                                        observation="Pearson correlation changes when IQR flags are excluded.",
                                        evidence={
                                            "Pearson r": full.coefficient,
                                            "After exclusion": reduced.coefficient,
                                            "Complete pairs": full.pairs,
                                            "Excluded flags": full.pairs
                                            - reduced.pairs,
                                        },
                                        limitation="Flags on either variable can be valid extremes. Compare ranks before deciding how to treat them.",
                                    ),
                                )
                            )
            relationships = [
                (left, right, cells[i][j])
                for i, (_, left) in enumerate(chosen)
                for j, (_, right) in enumerate(chosen[:i])
            ]
    items, omitted = observations(profile_columns, quality.outliers, relationships)
    for detail in profile_columns:
        s = detail.numeric
        if (
            s
            and s.valid >= 20
            and s.sample_standard_deviation
            and s.mean is not None
            and s.median is not None
        ):
            gap = abs(s.mean - s.median) / s.sample_standard_deviation
            if 0.25 <= gap < 10:
                ranked.append(
                    (
                        gap / 2,
                        s.valid,
                        Insight(
                            rule="center_gap",
                            columns=[detail.column],
                            observation="Mean and median differ by at least a quarter standard deviation.",
                            evidence={
                                "Mean": s.mean,
                                "Median": s.median,
                                "Valid observations": s.valid,
                            },
                            limitation="Compare the distribution for skew, clusters and extreme values.",
                        ),
                    )
                )
    items.sort(
        key=lambda item: (
            item.rule == "strong_pearson",
            abs(item.evidence.get("Pearson r", 0)),
            item.evidence.get("Complete pairs", 0),
        ),
        reverse=True,
    )
    combined = [
        entry[2] for entry in sorted(ranked, key=lambda e: e[:2], reverse=True)[:4]
    ] + items
    omitted += max(0, len(ranked) - 4) + max(0, len(combined) - MAX_INSIGHTS)
    items = combined[:MAX_INSIGHTS]
    service.store.active_metadata(token, dataset_id, version_id)
    return Insights(
        dataset_id=dataset_id,
        version_id=version_id,
        items=items,
        correlation_columns=len(chosen),
        numerical_columns=len(numerical),
        omitted_insights=omitted,
    )


@router.get("/missingness")
def missing_workbench(
    dataset_id: Identity,
    version_id: Identity,
    column: Identity,
    request: Request,
    response: Response,
    measure: Identity | None = None,
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id, raw=True
    ) as (snap, cols, _):
        i, _ = select(cols, column, {c.logical_type for c in cols})
        j = select(cols, measure, NUMERICAL)[0] if measure else None
        if i == j:
            raise ImportErrorResponse(
                422, "SAME_COLUMN", "Choose another comparison measure."
            )
        return {
            "dataset_id": dataset_id,
            "version_id": version_id,
            **missingness(snap, cols, i, j),
        }


@router.get("/sensitivity")
def simulations(
    dataset_id: Identity,
    version_id: Identity,
    x: Identity,
    y: Identity,
    request: Request,
    response: Response,
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id
    ) as (snap, cols, _):
        i, j = [select(cols, key, NUMERICAL)[0] for key in (x, y)]
        if i == j:
            raise ImportErrorResponse(
                422, "SAME_COLUMN", "Choose two different measurements."
            )
        a, b = numerical_arrays(snap, [i, j])
        gaps = np.fromiter((missing(row.values[j]) for row in snap.rows), bool)
        return {
            "dataset_id": dataset_id,
            "version_id": version_id,
            **sensitivity(a, b, gaps),
        }


@router.get("/association")
def associations(
    dataset_id: Identity,
    version_id: Identity,
    x: Identity,
    y: Identity,
    method: Literal["eta", "cramer"],
    request: Request,
    response: Response,
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id
    ) as (snap, cols, _):
        i = select(cols, x, CATEGORY_TYPES)[0]
        j = select(cols, y, NUMERICAL if method == "eta" else CATEGORY_TYPES)[0]
        if i == j:
            raise ImportErrorResponse(
                422, "SAME_COLUMN", "Choose two different columns."
            )
        return {
            "dataset_id": dataset_id,
            "version_id": version_id,
            **association(snap.rows, i, j, method == "eta"),
        }


@router.get("/robust")
def robust_summary(
    dataset_id: Identity,
    version_id: Identity,
    column: Identity,
    request: Request,
    response: Response,
):
    with snapshot_read(
        reads(request, response), owner_token(request), dataset_id, version_id
    ) as (snap, cols, _):
        i = select(cols, column, NUMERICAL)[0]
        x = numerical_arrays(snap, [i])[0]
        flagged = flags(x[np.isfinite(x)], "Modified Z")
        return {
            "dataset_id": dataset_id,
            "version_id": version_id,
            "stats": {
                **robust(x),
                "Modified Z flags": int(flagged.sum()) if flagged is not None else None,
            },
        }
