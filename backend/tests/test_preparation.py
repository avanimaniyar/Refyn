import json
from time import perf_counter

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install, query, version
from test_history import commit, navigate, review
from test_transformations import ENDPOINT, options, target

from app.exploration.schemas import ExplorerColumn
from app.ingestion.validation import ImportErrorResponse
from app.main import create_app
from app.quality.checks import clusters
from app.storage.snapshots import Snapshot, SnapshotRow
from app.transformations.patterns import BoundedPattern


@pytest.fixture
def sample(tmp_path):
    with TestClient(create_app(tmp_path / "data")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        data = install(
            client,
            "synthetic.json",
            json.dumps(
                [
                    {"x": x, "label": label, "y": y}
                    for x, label, y in [
                        (1, "AA", 1),
                        (3, "AA", 0),
                        (None, "AA", 3),
                        (None, "BB", 4),
                        (8, "CC", 5),
                        (None, None, 6),
                    ]
                ]
            ).encode(),
        )
        ids = {c["name"]: c["id"] for c in options(client, data)["columns"]}
        yield client, data, ids


def values(c, d):
    return [[v["text"] for v in row["cells"]] for row in query(c, d).json()["rows"]]


@pytest.mark.parametrize(
    "method,expected", [("mean", "4"), ("median", "3"), ("mode", "1")]
)
def test_group(sample, method, expected):
    c, d, ids = sample
    params = {
        "column_id": ids["x"],
        "groups": [ids["label"]],
        "method": method,
        "minimum": 2,
        "fallback": "global",
        "missing_keys": "leave",
        "indicator": "gap",
    }
    if method == "mode":
        params.update(
            column_id=ids["label"], groups=[ids["x"]], missing_keys="fallback"
        )
    p = review(c, d, "group_impute", params)
    assert p["impact"] and len(values(c, d)[0]) == 3
    new = commit(c, d, p)
    rows = values(c, new)
    if method != "mode":
        assert rows[2][0] == "2" and rows[3][0] == expected and rows[5][0] is None
        assert p["summary"]["Fallback rows"] == 1
    else:
        assert rows[5][1] == "AA"
    back = navigate(c, new, "undo").json()
    assert values(c, back) == values(c, d)
    assert values(c, navigate(c, back, "redo").json()) == rows


@pytest.mark.parametrize(
    "method,kwargs,expected",
    [
        ("standard", {}, (1 - np.mean([1, 3, 8])) / np.std([1, 3, 8])),
        ("robust", {}, -2 / 3.5),
        ("minmax", {}, 0),
        ("equal_width", {}, 1),
        ("quantile", {}, 1),
        ("ordinal", {"order": ["BB", "AA", "CC"]}, 1),
        ("frequency", {}, 0.6),
        ("add", {"constant": "3"}, 4),
        ("subtract", {"constant": "3"}, -2),
        ("multiply", {"constant": "3"}, 3),
        ("divide", {"constant": "2"}, 0.5),
        ("percentage", {"constant": "2"}, 50),
        ("sqrt", {}, 1),
        ("log", {}, 0),
        ("length", {}, 2),
        ("one_hot", {}, 1),
    ],
)
def test_derived(sample, method, kwargs, expected):
    c, d, ids = sample
    col = "label" if method in {"ordinal", "frequency", "length", "one_hot"} else "x"
    p = review(
        c,
        d,
        "derive_column",
        dict(
            column_id=ids[col], name="out", method=method, allow_rounding=True, **kwargs
        ),
    )
    assert any(item["metric"].startswith("out") for item in p["impact"])
    if method == "standard":
        body = p["parameters"]
        body["fitted"]["center"] = "0"
        assert (
            c.post(
                f"{ENDPOINT}/preview",
                headers=MUTATION,
                json={**target(d), "operation": "derive_column", "parameters": body},
            ).status_code
            == 422
        )
    assert float(values(c, commit(c, d, p))[0][3]) == pytest.approx(expected)


def test_domain_and_flags(sample):
    c, d, ids = sample
    params = {
        "column_id": ids["x"],
        "method": "divide",
        "other": ids["y"],
        "name": "ratio",
    }
    assert (
        c.post(
            f"{ENDPOINT}/preview",
            headers=MUTATION,
            json={**target(d), "operation": "derive_column", "parameters": params},
        ).status_code
        == 422
    )
    p = review(c, d, "derive_column", {**params, "failures": "null"})
    assert p["summary"]["Failed rows set to null"] == 1
    assert query(c, d, highlight=True).json()["rows"][2]["flags"][ids["x"]] == [
        "Null or absent"
    ]
    assert values(c, commit(c, d, p))[1][-1] is None


@pytest.mark.parametrize(
    "kind,params,count",
    [
        ("required", {}, 3),
        ("range", {"low": "2"}, 1),
        ("unique", {}, 0),
        ("allowed", {"column": "label", "allowed": ["AA"]}, 2),
        ("type", {"expected": "integer"}, 0),
        ("length", {"column": "label", "high": "1"}, 5),
        ("pattern", {"column": "label", "pattern": "^A+$"}, 2),
        ("compare", {"other": "y"}, 2),
        ("date", {"low": "2020-01-01"}, 3),
    ],
)
def test_rule(sample, kind, params, count):
    c, d, _ids = sample
    url = f"{API}/datasets/{d['id']}/quality/validate?version_id={version(d)}"
    response = c.post(
        url, headers=MUTATION, json={"column": "x", "kind": kind, **params}
    )
    assert response.status_code == 200, response.text
    assert response.json()["violations"] == len(response.json()["evidence"]) == count


def test_bounded():
    col = ExplorerColumn(
        id="a" * 32,
        name="label",
        logical_type="text",
        storage_dtype="object",
        type_source="confirmed",
    )
    labels = ["Alpha", "Alpha", "ＡLPHA", "Alphb", "Alpbb"]
    snap = Snapshot((), tuple(SnapshotRow(str(i), (s,)) for i, s in enumerate(labels)))
    assert [s["source"] for s in clusters(snap, [col], 0, 0.8)["suggestions"]] == [
        "Alphb",
        "ＡLPHA",
    ]
    for bad in ("(a+)+", "a+$", "a|b", "[z-a]"):
        with pytest.raises(ImportErrorResponse):
            BoundedPattern(bad)
    assert BoundedPattern("[A-Z]+").replace("abcABC", "$1") == "abc$1"


def test_timing(tmp_path):
    with TestClient(create_app(tmp_path / "data")) as c:
        c.post(f"{API}/sessions", headers=MUTATION)
        d = install(
            c,
            "synthetic.csv",
            ("x,label\n" + "".join(f"{i},a{i % 8}\n" for i in range(1000))).encode(),
        )
        start = perf_counter()
        p = review(
            c,
            d,
            "derive_column",
            {
                "column_name": "x",
                "method": "standard",
                "name": "scaled",
                "allow_rounding": True,
            },
        )
        print("1000 rows standard preview ms", round((perf_counter() - start) * 1000))
        assert p["impact"]


@pytest.mark.parametrize(
    "method,extra,want",
    [
        ("regex_replace", {"pattern": "A+", "replacement": "Z"}, "Z"),
        ("regex_extract", {"pattern": "^[A-Z]"}, "A"),
        ("remove_prefix", {"delimiter": "A"}, "A"),
        ("remove_suffix", {"delimiter": "A"}, "A"),
        ("split", {"delimiter": "A"}, ""),
        ("substring", {"start": 1}, "A"),
        ("whitespace", {}, "AA"),
        ("unicode", {"normalization": "NFKC"}, "AA"),
        ("combine", {"delimiter": "-"}, "AA-1"),
        ("condition", {"constant": "0"}, "Yes"),
    ],
)
def test_text(sample, method, extra, want):
    c, d, ids = sample
    if method == "combine":
        extra["additional"] = [ids["x"]]
    key = "x" if method == "condition" else "label"
    p = review(
        c,
        d,
        "derive_column",
        {"column_id": ids[key], "method": method, "name": "result", **extra},
    )
    assert values(c, commit(c, d, p))[0][3] == want


@pytest.mark.parametrize(
    "method,want", [("year", "2024"), ("month", "2"), ("day", "29"), ("weekday", "4")]
)
def test_dates(sample, method, want):
    c, _, _ = sample
    d = install(c, "synthetic.json", b'[{"d":"2024-02-29"}]', replace=True)
    p = review(
        c, d, "derive_column", {"column_name": "d", "method": method, "name": "feature"}
    )
    assert values(c, commit(c, d, p))[0][-1] == want


def test_policy(sample):
    c, d, ids = sample
    d = commit(
        c,
        d,
        review(
            c,
            d,
            "set_missing_policy",
            {"column_id": ids["label"], "policy": {"tokens": ["BB"]}},
        ),
    )
    assert query(c, d, highlight=True).json()["rows"][3]["flags"][ids["label"]] == [
        "Policy exclusion"
    ]
    p = review(
        c,
        d,
        "group_impute",
        {
            "column_id": ids["label"],
            "method": "mode",
            "minimum": 2,
            "fallback": "global",
            "missing_keys": "fallback",
            "groups": [ids["x"]],
        },
    )
    assert p["summary"]["Filled"] == 2
    assert values(c, commit(c, d, p))[3][1] == "AA"


def test_cluster_api(sample):
    c, d, ids = sample
    response = c.get(
        f"{API}/datasets/{d['id']}/quality/clusters",
        params={"version_id": version(d), "column_id": ids["label"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["distinct"] == 3


def test_reject_expansion(sample):
    c, _, _ = sample
    d = install(
        c,
        "synthetic.json",
        json.dumps([{"label": f"item{i}"} for i in range(17)]).encode(),
        replace=True,
    )
    for method in ["one_hot", "eval"]:
        response = c.post(
            f"{ENDPOINT}/preview",
            headers=MUTATION,
            json={
                **target(d),
                "operation": "derive_column",
                "parameters": {
                    "column_name": "label",
                    "method": method,
                    "name": "generated",
                },
            },
        )
        assert response.status_code == 422


@pytest.mark.parametrize("method", ["log", "sqrt"])
def test_domain(tmp_path, method):
    with TestClient(create_app(tmp_path / "store")) as c:
        c.post(f"{API}/sessions", headers=MUTATION)
        d = install(c, "synthetic.json", b'[{"x":-1},{"x":4}]')
        params = {
            "column_name": "x",
            "method": method,
            "name": "out",
            "allow_rounding": True,
        }
        assert (
            c.post(
                f"{ENDPOINT}/preview",
                headers=MUTATION,
                json={**target(d), "operation": "derive_column", "parameters": params},
            ).status_code
            == 422
        )
        p = review(c, d, "derive_column", {**params, "failures": "null"})
        assert p["summary"]["Failed rows set to null"] == 1
        assert (
            query(c, commit(c, d, p)).json()["rows"][0]["cells"][-1]["kind"] == "null"
        )
