import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install
from test_transformations import ENDPOINT, action, error, options, target

from app.analytics.distributions import categories, distribution
from app.analytics.relationships import numerical_arrays, pearson, scatter
from app.analytics.series import series
from app.ingestion.parsers import MISSING_FIELD
from app.ingestion.validation import ImportErrorResponse
from app.main import create_app
from app.storage.snapshots import Snapshot, SnapshotRow


def snapshot(*rows):
    return Snapshot(
        (), tuple(SnapshotRow(f"{i:032x}", row) for i, row in enumerate(rows, 1))
    )


def test_histogram_coverage_boundaries_quartiles_and_whiskers():
    base = snapshot(
        *[
            (value,)
            for value in (1, 2, 3, 4, 100, None, MISSING_FIELD, "NA", Decimal("1e400"))
        ]
    )
    coverage, bins, box = distribution(base, 0, "values", 3)
    assert coverage.model_dump() == {
        "total": 9,
        "valid": 5,
        "missing": 2,
        "incompatible": 2,
    }
    assert [(bin.lower, bin.upper, bin.count) for bin in bins] == [
        (1, 34, 4),
        (34, 67, 0),
        (67, 100, 1),
    ]
    assert (box.q1, box.median, box.q3, box.iqr) == pytest.approx((2, 3, 4, 2))
    assert (box.lower_whisker, box.upper_whisker, box.flagged) == (1, 4, 1)
    assert [(item.position, item.value) for item in box.examples] == [(5, 100)]
    _, boundary, _ = distribution(snapshot((0,), (5,), (10,)), 0, "values", 2)
    assert [item.count for item in boundary] == [1, 2]
    _, single, unstable = distribution(
        snapshot(
            (5,),
        ),
        0,
        "values",
        10,
    )
    assert (
        single[0].count == 1
        and unstable.flagged is None
        and unstable.lower_whisker is None
    )
    _, constant, constant_box = distribution(snapshot(*[(3,)] * 4), 0, "values", 16)
    assert constant[0].lower == constant[0].upper == 3
    assert (
        constant_box.flagged is None
        and constant_box.lower_whisker == constant_box.upper_whisker == 3
    )
    _, huge, _ = distribution(snapshot((-1.7e308,), (0,), (1.7e308,)), 0, "values", 2)
    assert sum(item.count for item in huge) == 3


def test_category_equality_other_and_denominators():
    values = ["Other", "Other", 1, True, "1", "", "NA", None, MISSING_FIELD]
    result, distinct, missing, denominator, omitted = categories(
        values, 2, "frequency", True
    )
    assert (distinct, missing, denominator, omitted) == (6, 2, 9, 4)
    assert [item.kind for item in result] == ["value", "value", "other", "missing"]
    assert result[0].value.text == "Other" and result[2].count == 4
    assert sum(item.percent for item in result) == pytest.approx(100)
    ordered, _, _, denominator, _ = categories(values, 30, "desc", False)
    assert denominator == 7 and all(item.kind == "value" for item in ordered)
    assert {item.value.kind for item in ordered if item.value.text == "1"} == {
        "integer",
        "text",
    }
    assert any(item.value.kind == "boolean" for item in ordered)
    assert categories([], 10, "asc", True) == ([], 0, 0, 0, 0)


def test_full_pairwise_pearson_and_deterministic_scatter():
    base = snapshot(
        *[(i, -2 * i, "major" if i % 2 else None) for i in range(1, 100)],
        (None, 5, "minor"),
        ("NA", 6, "minor"),
    )
    arrays = numerical_arrays(base, [0, 1])
    result = pearson(*arrays)
    assert result.pairs == 99 and result.coefficient == pytest.approx(-1)
    first = scatter(base, 0, 1, 2, 10)
    assert first == scatter(base, 0, 1, 2, 10)
    points, groups, sampled, coverage = first
    assert sampled and len(points) == 10
    assert [p.position for p in points] == sorted({p.position for p in points})
    assert (coverage.valid, coverage.missing, coverage.incompatible) == (99, 1, 1)
    assert [(item.kind, item.count) for item in groups] == [
        ("value", 50),
        ("missing", 49),
    ]
    assert pearson(np.ones(4), np.arange(4)).coefficient is None
    assert pearson(np.array([1, np.nan]), np.array([3, 2])).pairs == 1
    extreme = np.array([1.7e308, 1.6e308, -1.7e308])
    assert pearson(extreme, extreme).coefficient == pytest.approx(1)


def test_time_series_utc_gaps_measure_coverage_and_aggregation():
    offset = timezone(timedelta(hours=2))
    base = snapshot(
        (datetime(2025, 1, 5, 1, tzinfo=offset), 5),
        (datetime(2025, 1, 4, 1, tzinfo=UTC), 3),
        (datetime(2025, 1, 6, tzinfo=UTC), None),
        (datetime(2025, 1, 9, tzinfo=UTC), "NA"),
        (None, 99),
        ("01/02/25", 4),
    )
    result, dates, measures, timezone_label = series(
        base, 0, "datetime", 1, "daily", "median"
    )
    assert timezone_label == "UTC"
    assert [period.start for period in result] == [
        "2025-01-04",
        "2025-01-06",
        "2025-01-09",
    ]
    assert [period.value for period in result] == [4, None, None]
    assert [period.gap_before for period in result] == [False, True, True]
    assert (dates.valid, dates.missing, dates.incompatible) == (4, 1, 1)
    assert (measures.valid, measures.missing, measures.incompatible) == (2, 1, 1)
    count, *_ = series(base, 0, "datetime", None, "weekly", "count")
    assert [(period.start, period.value) for period in count] == [
        ("2024-12-30", 2),
        ("2025-01-06", 2),
    ]
    dates_only = snapshot((date(2025, 1, 1), 2), (date(2025, 1, 1), 4))
    for aggregation, expected in (("sum", 6), ("mean", 3), ("min", 2), ("max", 4)):
        assert (
            series(dates_only, 0, "date", 1, "yearly", aggregation)[0][0].value
            == expected
        )
    with pytest.raises(ImportErrorResponse, match="timezone"):
        series(
            snapshot((datetime(2025, 1, 1),), (datetime(2025, 1, 1, tzinfo=UTC),)),
            0,
            "datetime",
            None,
            "daily",
            "count",
        )


def test_http_analytics_authorization_version_ties_and_zero_rows(tmp_path):
    with TestClient(create_app(tmp_path / "workspace")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        data = install(
            client,
            "analytics.json",
            b'[{"x":1,"y":2,"c":"Alpha","day":"2025-01-01"},{"x":1,"y":2,"c":"Other","day":"2025-01-01"},'
            b'{"x":3,"y":6,"c":"Alpha","day":"2025-01-03"},{"x":3,"day":"2025-01-04"},{"x":null,"y":8,"day":"2025-01-04"}]',
        )
        path = f"{API}/datasets/{data['id']}/analytics"
        scope = {"version_id": target(data)["version_id"]}
        x, y, c, day = [col["id"] for col in options(client, data)["columns"]]
        response = client.get(f"{path}/summary", params=scope)
        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store"
        stats = response.json()["columns"][0]["numeric"]
        assert stats["mean"] == stats["median"] == 2
        assert stats["sample_variance"] == pytest.approx(4 / 3)
        assert (stats["modes"], stats["mode_count"], stats["mode_frequency"]) == (
            [1, 3],
            2,
            2,
        )
        assert response.json()["columns"][0]["column"]["missing"] == 1
        matrix_result = client.get(
            f"{path}/correlation", params={**scope, "column_ids": [x, y]}
        ).json()
        assert matrix_result["cells"][0][1]["pairs"] == 3
        assert matrix_result["cells"][0][1]["coefficient"] == pytest.approx(1)
        assert (
            client.get(
                f"{path}/categories",
                params={**scope, "column_id": c, "include_missing": True},
            ).json()["denominator"]
            == 5
        )
        grouped = client.get(
            f"{path}/time-series",
            params={**scope, "date_column": day, "interval": "daily"},
        ).json()
        assert [item["value"] for item in grouped["periods"]] == [2, 1, 2]
        assert grouped["periods"][1]["gap_before"]
        error(
            client.get(f"{path}/distribution", params={**scope, "column_id": c}),
            422,
            "ANALYTICS_TYPE",
        )
        error(
            client.get(f"{path}/correlation", params={**scope, "column_ids": [x, x]}),
            422,
            "MATRIX_LIMIT",
        )
        manifest = client.get(f"{API}/datasets/{data['id']}/history").json()
        assert len(manifest["versions"]) == 1
        reviewed = client.post(
            f"{ENDPOINT}/preview",
            headers=MUTATION,
            json={
                **target(data),
                "operation": "filter_rows",
                "parameters": {
                    "action": "keep",
                    "combine": "and",
                    "conditions": [
                        {"column_id": x, "operator": "greater_than", "value": "9"}
                    ],
                },
            },
        ).json()
        zero = action(client, data, reviewed).json()["dataset"]
        error(client.get(f"{path}/summary", params=scope), 409, "STALE_VERSION")
        zeros = {"version_id": target(zero)["version_id"]}
        empty = client.get(
            f"{path}/distribution", params={**zeros, "column_id": x}
        ).json()
        assert (
            empty["coverage"]["total"] == 0
            and empty["bins"] == []
            and empty["box"]["median"] is None
        )
        assert (
            client.get(f"{path}/summary", params=zeros).json()["columns"][0]["numeric"][
                "sample_variance"
            ]
            is None
        )
        client.cookies.clear()
        client.post(f"{API}/sessions", headers=MUTATION)
        error(client.get(f"{path}/summary", params=zeros), 404, "DATASET_NOT_FOUND")


def test_insights_thresholds_and_evidence(tmp_path):
    with TestClient(create_app(tmp_path / "workspace")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        records = [
            {
                "x": index,
                "y": -3 * index,
                "constant": 1,
                "group": "North" if index < 18 else "South",
                "extreme": index if index < 23 else 250,
                "short": index if index < 8 else None,
            }
            for index in range(24)
        ]
        data = install(client, "insights.json", json.dumps(records).encode())
        response = client.get(
            f"{API}/datasets/{data['id']}/analytics/insights",
            params={"version_id": target(data)["version_id"]},
        )
        assert response.status_code == 200, response.text
        items = response.json()["items"]
        evidence = {
            (item["rule"], tuple(c["name"] for c in item["columns"])): item["evidence"]
            for item in items
        }
        assert evidence["strong_pearson", ("y", "x")]["Pearson r"] == pytest.approx(-1)
        assert evidence["dominant_category", ("group",)]["Share (%)"] == 75
        assert evidence["iqr_extremes", ("extreme",)]["Flagged"] == 1
        assert evidence["constant_numeric", ("constant",)]["Valid observations"] == 24
        assert evidence["small_sample", ("short",)]["Valid observations"] == 8
        assert evidence["analytical_coverage", ("short",)]["Missing"] == 16
        assert all(item["limitation"] for item in items)
