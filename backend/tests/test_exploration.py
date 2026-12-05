import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.exploration.profiling import numeric_profile, temporal_profile
from app.main import create_app

API = "/api/v1"
MUTATION = {"X-Refyn-Import": "1"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "data")) as browser:
        browser.post(f"{API}/sessions", headers=MUTATION)
        yield browser


def install(client, filename, data, replace=False):
    staged = client.post(
        f"{API}/datasets/import/preview",
        headers=MUTATION,
        files={"file": (filename, data)},
    )
    assert staged.status_code == 200, staged.text
    body = staged.json()
    result = client.post(
        f"{API}/datasets/import/confirm",
        headers=MUTATION,
        json={
            "staged_import_id": body["staged_import_id"],
            "revision": body["revision"],
            "replace": replace,
        },
    )
    assert result.status_code == 200, result.text
    return result.json()


def version(dataset):
    return dataset["active_version"]["id"]


def profile(client, dataset):
    result = client.get(
        f"{API}/datasets/{dataset['id']}/profile",
        params={"version_id": version(dataset)},
    )
    assert result.status_code == 200, result.text
    return result.json()


def column(client, dataset, key):
    result = client.get(
        f"{API}/datasets/{dataset['id']}/profile/columns/{key}",
        params={"version_id": version(dataset)},
    )
    assert result.status_code == 200, result.text
    return result.json()


def query(client, dataset, **options):
    return client.post(
        f"{API}/datasets/{dataset['id']}/rows/query",
        json={"version_id": version(dataset), **options},
    )


def test_profile_null_absent_duplicate_counts_and_text_tokens(client):
    dataset = install(
        client,
        "values.json",
        (
            b'[{"value":null,"category":"NA"},{"value":null,"category":"NA"},'
            b'{"category":"NA"},{"value":null,"category":"NA"},{"value":" ","category":"north"},'
            b'{"value":"","category":"North"},{"value":"null","category":"N/A"}]'
        ),
    )
    overview = profile(client, dataset)
    assert (overview["rows"], overview["columns"], overview["total_cells"]) == (
        7,
        2,
        14,
    )
    assert overview["missing_cells"] == 4
    assert overview["non_missing_cells"] == 10
    assert overview["missing_percent"] == pytest.approx(100 * 4 / 14)
    assert (
        overview["duplicate_excess"],
        overview["duplicate_group_rows"],
        overview["duplicate_groups"],
    ) == (2, 3, 1)
    values, categories = overview["column_summaries"]
    assert values["missing_like_text"] == 3
    assert values["distinct"] == 3
    assert values["uniqueness_percent"] == 100
    assert values["completeness_percent"] == pytest.approx(300 / 7)
    assert categories["missing"] == 0 and categories["distinct"] == 4
    top = column(client, dataset, categories["id"])["top_values"]
    assert top[0]["value"]["text"] == "NA" and top[0]["count"] == 4
    assert top[0]["percent"] == pytest.approx(400 / 7)
    assert {item["value"]["text"] for item in top} == {"NA", "N/A", "North", "north"}


def test_numerical_statistics_known_fixture_capped_modes_and_histogram(client):
    dataset = install(client, "numbers.csv", b"amount,constant\n1,4\n2,4\n3,4\n4,4\n")
    overview = profile(client, dataset)
    summary = column(client, dataset, overview["column_summaries"][0]["id"])["numeric"]
    assert summary["mean"] == pytest.approx(2.5)
    assert summary["median"] == pytest.approx(2.5)
    assert summary["sample_variance"] == pytest.approx(5 / 3)
    assert summary["sample_standard_deviation"] == pytest.approx((5 / 3) ** 0.5)
    assert summary["q1"] == pytest.approx(1.75)
    assert summary["q3"] == pytest.approx(3.25)
    assert summary["range"] == 3 and summary["iqr"] == pytest.approx(1.5)
    assert summary["modes"] == [1, 2, 3, 4]
    assert sum(item["count"] for item in summary["histogram"]) == 4
    constant = column(client, dataset, overview["column_summaries"][1]["id"])["numeric"]
    assert constant["sample_variance"] == 0
    assert constant["histogram"] == [{"label": "4", "count": 4, "lower": 4, "upper": 4}]
    tied = numeric_profile(list(range(15)))
    assert tied.mode_count == 15 and len(tied.modes) == 10


def test_numerical_invalid_out_of_range_single_and_empty():
    assert numeric_profile([]).mean is None
    single = numeric_profile([False, "1e99999", "1e-99999", float("inf"), "3"])
    assert single.valid == 1 and single.invalid == 4
    assert single.sample_variance is None and single.mean == 3
    extremes = numeric_profile([1.7e308, -1.7e308])
    assert extremes.range is None and extremes.sample_variance is None
    maximum = 1.7976931348623157e308
    assert numeric_profile([maximum] * 3).mean == maximum
    assert sum(item.count for item in extremes.histogram) == 2


def test_all_null_mixed_high_cardinality_and_leading_zeros(client):
    data = b'{"blank":null,"mixed":1,"account_id":"001"},{"blank":null,"mixed":true,"account_id":"002"},'
    data += b'{"blank":null,"mixed":"1","account_id":"001"}'
    dataset = install(client, "types.json", b"[" + data + b"]")
    blank, mixed, account = profile(client, dataset)["column_summaries"]
    assert blank["distinct"] == 0 and blank["uniqueness_percent"] is None
    assert blank["missing_percent"] == 100 and blank["completeness_percent"] == 0
    assert mixed["logical_type"] == "mixed" and mixed["distinct"] == 3
    detail = column(client, dataset, mixed["id"])
    assert {item["value"]["kind"] for item in detail["top_values"]} == {
        "integer",
        "boolean",
        "text",
    }
    assert account["logical_type"] == "text"
    assert (
        column(client, dataset, account["id"])["top_values"][0]["value"]["text"]
        == "001"
    )
    data = "labels\n" + "\n".join(f"Group {index}" for index in range(15))
    many = install(client, "many.csv", data.encode(), replace=True)
    labels = profile(client, many)["column_summaries"][0]["id"]
    detail = column(client, many, labels)
    assert len(detail["top_values"]) == 10
    assert detail["remaining_distinct"] == detail["remaining_count"] == 5


def test_temporal_range_offsets_and_unparsed_dates(client):
    dataset = install(
        client,
        "dates.csv",
        b"date,stamp\n2025-01-02,2025-06-02T02:00:00+02:00\n2025-02-15,2025-06-01T23:30:00Z\n",
    )
    dates, stamps = profile(client, dataset)["column_summaries"]
    times = column(client, dataset, stamps["id"])["temporal"]
    assert times["earliest"] == "2025-06-01T23:30:00Z"
    assert times["latest"] == "2025-06-02T02:00:00+02:00"
    time_bins = [item["label"] for item in times["distribution"]]
    assert time_bins == ["2025-06-01", "2025-06-02"]
    detail = column(client, dataset, dates["id"])["temporal"]
    assert detail["earliest"] == "2025-01-02" and detail["latest"] == "2025-02-15"
    assert temporal_profile(["02/03/2025", "2025-02-03"], "date").invalid == 1
    mixed_zone = temporal_profile(["2025-02-03T04:00Z", "2025-02-03T03:00"], "datetime")
    assert mixed_zone.valid == 2 and mixed_zone.earliest is None and mixed_zone.note


def test_pagination_search_filters_sort_projection_and_full_cell(client):
    long = "é" * 230
    data = "order_id,amount,region,notes\n" + "\n".join(
        f"{index:03},{index},{'South' if index % 2 else 'North'},{long if index == 10 else ''}"
        for index in range(1, 61)
    )
    dataset = install(client, "page.csv", data.encode())
    columns = profile(client, dataset)["column_summaries"]
    order, amount, region, notes = [item["id"] for item in columns]
    first = client.get(
        f"{API}/datasets/{dataset['id']}/rows",
        params={"version_id": version(dataset), "page_size": 25},
    ).json()
    second = client.get(
        f"{API}/datasets/{dataset['id']}/rows",
        params={
            "version_id": version(dataset),
            "page": 2,
            "page_size": 25,
            "columns": [order],
        },
    ).json()
    assert first["rows"][0]["cells"][0]["text"] == "001"
    assert len(first["rows"]) == len(second["rows"]) == 25
    assert second["rows"][0]["cells"][0]["text"] == "026"
    assert len(second["columns"]) == 1 and len(second["schema_columns"]) == 4
    desc = query(
        client, dataset, page_size=50, sort_column=amount, direction="desc"
    ).json()
    assert [row["cells"][1]["text"] for row in desc["rows"][:3]] == ["60", "59", "58"]
    assert desc["rows"][-1]["cells"][1]["text"] == "11"
    assert desc["rows"][-1]["id"] == first["rows"][10]["id"]
    found = query(
        client,
        dataset,
        search="north",
        filter_column=amount,
        operator="greater_than",
        value="56",
    ).json()
    assert found["matching_rows"] == 2
    assert [row["cells"][1]["text"] for row in found["rows"]] == ["58", "60"]
    assert (
        query(
            client, dataset, filter_column=region, operator="contains", value="sOu"
        ).json()["matching_rows"]
        == 30
    )
    assert (
        query(client, dataset, filter_column=notes, operator="is_missing").json()[
            "matching_rows"
        ]
        == 0
    )
    assert (
        query(client, dataset, filter_column=notes, operator="equals", value="").json()[
            "matching_rows"
        ]
        == 59
    )
    row_id = first["rows"][9]["id"]
    assert first["rows"][9]["cells"][3]["truncated"] is True
    full = client.get(
        f"{API}/datasets/{dataset['id']}/rows/{row_id}/cells/{notes}",
        params={"version_id": version(dataset)},
    )
    assert full.json() == {"kind": "text", "text": long, "truncated": False}
    assert (
        query(
            client, dataset, filter_column=amount, operator="contains", value="1"
        ).status_code
        == 422
    )
    error = query(
        client,
        dataset,
        filter_column=amount,
        operator="greater_than",
        value="private query",
    )
    assert error.status_code == 422 and "private query" not in error.text
    assert query(client, dataset, page_size=42).status_code == 422


def test_text_and_typed_sort_missing_last(client):
    dataset = install(
        client,
        "sort.json",
        b'[{"n":10,"label":"b"},{"n":2,"label":"A"},{"n":null,"label":"C"},{"label":"a"},{"n":2,"label":"B"}]',
    )
    number, label = [
        item["id"] for item in profile(client, dataset)["column_summaries"]
    ]
    result = query(client, dataset, sort_column=number).json()
    assert [row["cells"][0]["kind"] for row in result["rows"]] == [
        "integer",
        "integer",
        "integer",
        "null",
        "absent",
    ]
    assert [row["cells"][1]["text"] for row in result["rows"]] == [
        "A",
        "B",
        "b",
        "C",
        "a",
    ]
    labels = query(client, dataset, sort_column=label).json()
    assert [row["cells"][1]["text"] for row in labels["rows"]] == [
        "A",
        "a",
        "B",
        "b",
        "C",
    ]
    assert (
        query(
            client, dataset, filter_column=number, operator="not_equals", value="2"
        ).json()["matching_rows"]
        == 1
    )
    assert (
        query(client, dataset, filter_column=number, operator="is_missing").json()[
            "matching_rows"
        ]
        == 2
    )


def test_cache_version_expiry_replacement_isolation_and_immutable_read(
    client, monkeypatch
):
    dataset = install(client, "cache.csv", b"amount\n10\n2\n")
    reads = client.app.state.dataset_reads
    store = client.app.state.import_store
    token = client.cookies.get("refyn_import")
    artifact = store.owners[token].active.path
    before = {
        path.relative_to(artifact): path.read_bytes()
        for path in artifact.rglob("*")
        if path.is_file()
    }
    first = profile(client, dataset)
    assert len(reads.cache) == 1
    from app.exploration import service

    real_build = service.build_profile

    def unexpected(*_):
        pytest.fail("Cached profile was recalculated")

    with monkeypatch.context() as patch:
        patch.setattr(service, "build_profile", unexpected)
        assert profile(client, dataset) == first
        query(client, dataset, sort_column=first["column_summaries"][0]["id"])
        column(client, dataset, first["column_summaries"][0]["id"])
    assert {
        path.relative_to(artifact): path.read_bytes()
        for path in artifact.rglob("*")
        if path.is_file()
    } == before
    outsider = TestClient(client.app)
    outsider.post(f"{API}/sessions", headers=MUTATION)
    assert (
        outsider.get(
            f"{API}/datasets/{dataset['id']}/profile",
            params={"version_id": version(dataset)},
        ).status_code
        == 404
    )
    assert query(outsider, dataset).status_code == 404
    snapshot = store.read_version(token, dataset["id"])
    revision = store.create_version(
        token,
        dataset["id"],
        version(dataset),
        snapshot,
        operation="test",
        parameters={},
    )
    assert not reads.cache
    assert query(client, dataset).status_code == 409
    changed = {**dataset, "active_version": revision.model_dump(mode="json")}
    assert profile(client, changed)["version"]["number"] == "V02"
    assert service.build_profile is real_build
    replacement = install(client, "fresh.csv", b"new\n2\n", replace=True)
    assert not reads.cache
    profile(client, replacement)
    store.owners[token].last_activity = datetime.now(UTC) - timedelta(hours=3)
    assert query(client, replacement).status_code == 401
    assert not reads.cache


def test_simultaneous_cache_misses_share_one_calculation(client, monkeypatch):
    from app.exploration import service

    dataset = install(client, "concurrent.csv", b"amount\n10\n2\n")
    reads = client.app.state.dataset_reads
    token = client.cookies.get("refyn_import")
    entered = threading.Event()
    release = threading.Event()
    real_build = service.build_profile
    calls = []

    def blocked(*args):
        calls.append(1)
        entered.set()
        assert release.wait(5)
        return real_build(*args)

    monkeypatch.setattr(service, "build_profile", blocked)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(reads.profile, token, dataset["id"], version(dataset))
        try:
            assert entered.wait(5)
            second = pool.submit(reads.profile, token, dataset["id"], version(dataset))
        finally:
            release.set()
        assert first.result(timeout=5) is second.result(timeout=5)
    assert calls == [1]
