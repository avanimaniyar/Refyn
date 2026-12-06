import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install, query, version

from app.exploration.schemas import DatasetProfile, ExplorerColumn
from app.main import create_app
from app.quality.assessment import RULES, assess, severity
from app.quality.detectors import detect_column
from app.quality.outliers import detect_outliers
from app.storage.snapshots import Snapshot, SnapshotRow


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "data")) as browser:
        browser.post(f"{API}/sessions", headers=MUTATION)
        yield browser


def read(client, dataset, path="quality", **params):
    response = client.get(
        f"{API}/datasets/{dataset['id']}/{path}",
        params={"version_id": version(dataset), **params},
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_weighted_scores_and_read_only_evidence(client):
    records = [
        {"amount": 1, "region": "North"},
        {"amount": 1, "region": "North"},
        {"amount": 2, "region": "north "},
        {"amount": None, "region": "North"},
    ]
    records += [{"amount": number, "region": "North"} for number in range(3, 7)]
    dataset = install(client, "fixture.json", json.dumps(records).encode())
    before = query(client, dataset).json()
    store = client.app.state.import_store
    owner = next(iter(store.owners.values()))
    original_files = {
        path: path.read_bytes()
        for path in owner.active.path.rglob("*")
        if path.is_file()
    }
    result = read(client, dataset)
    assert result["missing_cells"] == 1
    assert result["duplicate_excess"] == result["duplicate_groups"] == 1
    assert result["duplicate_group_rows"] == 2
    dimensions = {item["key"]: item for item in result["dimensions"]}
    assert dimensions["completeness"]["score"] == 93.75
    assert dimensions["uniqueness"]["score"] == 87.5
    assert dimensions["validity"]["score"] == 100
    assert dimensions["consistency"]["score"] == 87.5
    assert result["score"] == 91.875
    assert sum(item["effective_weight"] for item in dimensions.values()) == 100
    issues = {item["subtype"]: item for item in result["issues"]}
    duplicates = issues["duplicates"]
    assert duplicates["severity"] == "medium"
    assert issues["category_variants"]["severity"] == "low"
    evidence = read(client, dataset, f"quality/issues/{duplicates['id']}")
    assert [item["row_id"] for item in evidence["examples"]] == [
        item["id"] for item in before["rows"][:2]
    ]
    scoped = query(client, dataset, issue_id=duplicates["id"]).json()
    assert (scoped["matching_rows"], scoped["total_rows"]) == (2, 8)
    assert scoped["rows"] == before["rows"][:2]
    recommendations = read(client, dataset, "recommendations")
    assert recommendations == read(client, dataset, "recommendations")
    assert any(
        item["family"] == "median_imputation"
        for item in recommendations["recommendations"]
    )
    assert before == query(client, dataset).json()
    assert original_files == {
        path: path.read_bytes()
        for path in owner.active.path.rglob("*")
        if path.is_file()
    }
    assert client.get(f"{API}/datasets/{dataset['id']}").json() == dataset


def test_unavailable_dimensions_and_placeholder_examples(client):
    dataset = install(
        client,
        "tokens.json",
        json.dumps(
            [{"value": "NA"}] * 14 + [{"value": ""}, {"value": " "}, {"value": None}]
        ).encode(),
    )
    result = read(client, dataset)
    completeness, uniqueness, consistency, validity = result["dimensions"]
    assert result["missing_like"] == 16
    assert (
        result["empty_strings"],
        result["whitespace_only"],
        result["placeholder_tokens"],
    ) == (1, 1, 14)
    assert completeness["numerator"] == 16
    for dimension in (consistency, validity):
        assert dimension["applicable"] is False
        assert dimension["score"] is None
        assert dimension["effective_weight"] == 0
    assert result["score"] == pytest.approx((30 * 1600 / 17 + 25 * 400 / 17) / 55)
    assert uniqueness["denominator"] == 17
    issue = next(item for item in result["issues"] if item["subtype"] == "missing_like")
    detail = read(client, dataset, f"quality/issues/{issue['id']}")
    assert len(detail["examples"]) == 10
    assert detail["examples"][0]["values"][0]["value"]["text"] == "NA"


def test_empty_and_all_missing(client):
    dataset = install(client, "all-missing.json", b'[{"col":null},{"col":null}]')
    profile = DatasetProfile.model_validate(read(client, dataset, "profile"))
    empty = profile.model_copy(
        update={
            "rows": 0,
            "columns": 0,
            "total_cells": 0,
            "missing_cells": 0,
            "missing_percent": None,
            "duplicate_excess": 0,
            "duplicate_groups": 0,
            "duplicate_group_rows": 0,
            "column_summaries": [],
        }
    )
    assessment = assess(empty, Snapshot((), ()), []).assessment
    assert assessment.score is None
    assert all(item.unavailable_reason for item in assessment.dimensions)
    assert all(item.score is None for item in assessment.dimensions)
    result = read(client, dataset)
    assert result["dimensions"][0]["score"] == 0
    assert result["score"] == pytest.approx(25 * 50 / 55)


def test_outliers_use_finite_values_and_do_not_affect_scores(client):
    values = list(range(20)) + [1000]
    dataset = install(
        client,
        "numbers.json",
        json.dumps([{"measurement": value} for value in values]).encode(),
    )
    assessment = read(client, dataset)
    assert assessment["score"] == 100
    for method in ("iqr", "zscore"):
        result = read(client, dataset, "quality/outliers", method=method)["columns"][0]
        assert result["flagged"] == 1
        assert result["observations"] == 21
        detail = read(client, dataset, f"quality/issues/{result['issue_id']}")
        assert not detail["issue"]["scores"]
        assert detail["examples"][0]["values"][0]["value"]["text"] == "1000"


@pytest.mark.parametrize(
    ("method", "values", "expected"),
    [
        ("iqr", [0, 0, 1, 3], 0),
        ("iqr", [1, 1, 1, 100], 1),
        ("iqr", [1, 1, 1, 1, 100], None),
        ("iqr", [0, 1, 100], None),
        ("zscore", [0] * 9 + [100], None),
        ("zscore", [0] * 10 + [100], 1),
        ("zscore", [1] * 11, None),
        ("iqr", [-1.7e308, -1.6e308, 1.6e308, 1.7e308], 0),
    ],
)
def test_outlier_conventions(method, values, expected):
    pairs = [
        (SnapshotRow(str(index), (value,)), value) for index, value in enumerate(values)
    ]
    result = detect_outliers("value", pairs, len(values) + 2, method)
    assert result.metric.flagged == expected
    assert result.metric.excluded == 2


def test_conversion_edges_and_ambiguous_text():
    def check(kind, values):
        rows = tuple(
            SnapshotRow(str(index), (value,)) for index, value in enumerate(values)
        )
        return detect_column(
            rows,
            0,
            ExplorerColumn(id="x", name="x", logical_type=kind, storage_dtype="object"),
        )

    numbers = check(
        "decimal",
        [1.0, Decimal("1e-999"), Decimal("1e999"), float("inf"), "invalid", "NA"],
    )
    assert (
        numbers.native_checked,
        numbers.native_failures,
        numbers.finite_observations,
    ) == (4, 1, 1)
    findings = {item.subtype: len(item.rows) for item in numbers.candidates}
    assert findings == {
        "conversion_review": 3,
        "native_nonfinite": 1,
        "missing_like": 1,
    }
    assert {
        item.subtype for item in check("mixed", [True, "01/02/2024"]).candidates
    } == {"mixed_type", "ambiguous_date"}


@pytest.mark.parametrize(
    ("share", "expected"),
    [
        (0.01, "low"),
        (4.999, "low"),
        (5, "medium"),
        (19.999, "medium"),
        (20, "high"),
    ],
)
def test_priority_boundaries(share, expected):
    assert severity(RULES["missing"], share) == expected
    assert severity(RULES["category_variants"], share) == "low"
    assert severity(RULES["iqr"], share) == "informational"


def test_identifier_gaps_get_review_without_imputation(client):
    dataset = install(
        client, "identifiers.json", b'[{"accountId":1},{"accountId":null}]'
    )
    recommendation = read(client, dataset, "recommendations")["recommendations"][0]
    assert recommendation["family"] == "missing_values"


def test_quality_cache_ownership_and_cleanup(client):
    dataset = install(client, "scores.csv", b"amount\n1\n2\n")
    result = read(client, dataset)
    reads = client.app.state.dataset_reads
    key = (dataset["id"], version(dataset))
    cached = reads.quality_cache[key]
    assert read(client, dataset) == result
    assert reads.quality_cache[key] is cached
    url = f"{API}/datasets/{dataset['id']}/quality"
    assert client.get(url, params={"version_id": "a" * 32}).status_code == 409
    visitor = TestClient(client.app)
    assert visitor.get(url, params={"version_id": version(dataset)}).status_code == 401
    visitor.post(f"{API}/sessions", headers=MUTATION)
    assert visitor.get(url, params={"version_id": version(dataset)}).status_code == 404
    assert query(client, dataset, issue_id="a" * 32).status_code == 404
    store = client.app.state.import_store
    token = next(iter(store.owners))
    snapshot = store.read_version(token, dataset["id"])
    new_version = store.create_version(
        token,
        dataset["id"],
        version(dataset),
        snapshot,
        operation="test",
        parameters={},
    )
    updated = {**dataset, "active_version": new_version.model_dump(mode="json")}
    assert key not in reads.quality_cache
    assert read(client, updated)["version_id"] == new_version.id
    replacement = install(client, "replacement.csv", b"next\n3\n", replace=True)
    assert key not in reads.quality_cache
    read(client, replacement)
    store.owners[token].last_activity = datetime.now(UTC) - timedelta(hours=3)
    store.sweep()
    assert not reads.quality_cache


@pytest.mark.parametrize(
    ("name", "missing", "expected_findings"),
    [
        ("retail-sales", 0, {"category_variants", "iqr", "zscore"}),
        (
            "customer-records",
            3,
            {
                "missing",
                "categorical_whitespace",
                "category_variants",
                "ambiguous_date",
                "mixed_type",
            },
        ),
        ("housing-prices", 0, {"category_variants", "iqr", "zscore"}),
    ],
)
def test_intentional_sample_quality_findings(client, name, missing, expected_findings):
    download = client.get(f"{API}/datasets/samples/{name}/download")
    filename = download.headers["content-disposition"].split('"')[1]
    dataset = install(client, filename, download.content)
    result = read(client, dataset)
    assert result["missing_cells"] == missing
    assert result["missing_like"] == result["duplicate_excess"] == 1
    assert expected_findings <= {issue["subtype"] for issue in result["issues"]}
    validity = next(
        dimension
        for dimension in result["dimensions"]
        if dimension["key"] == "validity"
    )
    if name == "customer-records":
        assert (validity["numerator"], validity["denominator"], validity["score"]) == (
            179,
            179,
            100,
        )
        spend = next(
            column for column in result["columns"] if column["name"] == "annual_spend"
        )
        issue = next(
            item
            for item in result["issues"]
            if item["subtype"] == "missing" and item["column_ids"] == [spend["id"]]
        )
        detail = read(client, dataset, f"quality/issues/{issue['id']}")
        assert [example["position"] for example in detail["examples"]] == [61, 65]
        assert [
            example["values"][0]["value"]["kind"] for example in detail["examples"]
        ] == ["null", "absent"]
        assert "one option" in detail["recommendations"][0]["rationale"]
    else:
        assert validity["score"] is None
        assert validity["unavailable_reason"]


def test_csv_analytical_range_is_review_only(client):
    dataset = install(client, "magnitudes.csv", b"amount\n1\n1e999\n")
    result = read(client, dataset)
    validity = next(
        dimension
        for dimension in result["dimensions"]
        if dimension["key"] == "validity"
    )
    assert validity["score"] is None
    finding = next(
        issue for issue in result["issues"] if issue["subtype"] == "conversion_review"
    )
    assert finding["affected"] == 1
    assert not finding["scores"]
