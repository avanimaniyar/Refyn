import json
from collections import Counter
from decimal import Decimal

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.spatial.distance import jensenshannon
from scipy.stats import ks_2samp, wasserstein_distance
from test_history import commit
from test_relations import add, post
from test_transformations import preview

from app.analytics.drift import compare, distance, divergence, histogram
from app.analytics.readiness import readiness, vif
from app.api import assessments
from app.api.assessments import Readiness
from app.ingestion.parsers import MISSING_FIELD
from app.ingestion.schemas import Column, MissingPolicy
from app.ingestion.validation import ImportErrorResponse
from app.main import create_app
from app.storage.snapshots import Snapshot, SnapshotRow


def table(rows, kinds):
    return Snapshot(
        (), tuple(SnapshotRow(str(i), tuple(r)) for i, r in enumerate(rows))
    ), [
        Column(name=f"c{i}", logical_type=k, storage_dtype="object")
        for i, k in enumerate(kinds.split())
    ]


def ml(source, features, task="classification", **extra):
    config = Readiness(
        stamp="a" * 64,
        left={"dataset": "a" * 32, "version": "b" * 32},
        task=task,
        target=0,
        features=features,
        **extra,
    )
    return readiness(*source, config)


@pytest.mark.parametrize(
    "a,b",
    [
        ([1.0, 1.0, 2.0, 3.0], [0.0, 0.0, 2.0, 5.0, 6.0]),
        ([4.0], [4.0]),
        ([-2.0, 1.0, 2.0], [3.0, 4.0]),
        ([1e120, 1e-120, -1e120], [0.0, 0.0, 1e120]),
    ],
)
def test_numeric_reference(a, b):
    ks, w = distance(a, b)
    assert ks == pytest.approx(ks_2samp(a, b).statistic)
    assert w == pytest.approx(wasserstein_distance(a, b))
    bins = histogram(a, b)
    assert sum(v["left"] for v in bins) == len(a)
    assert sum(v["right"] for v in bins) == len(b)


def test_extremes():
    assert distance([-1e308], [1e308]) == (1.0, None)
    assert distance([-1e308, 1e308], [0.0])[1] == pytest.approx(1e308)
    a = table([[Decimal("1e800")], [Decimal("1e-900")], [1e308]], "decimal")
    b = table([[-1e308]], "decimal")
    data = compare(a, b, [[0, 0]], [])
    json.dumps(data, allow_nan=False)
    p = data["columns"][0]
    assert p["left"]["excluded"] == 2 and p["ks"] == 1 and p["wasserstein"] is None


def test_categorical_reference_and_changes():
    a, b = Counter("aaab"), Counter("bcc")
    assert divergence(a, b) == pytest.approx(
        jensenshannon([3, 1, 0], [0, 1, 2], base=2) ** 2
    )
    assert divergence(a, a) == 0
    assert divergence(a, Counter("zzz")) == 1
    x = table(
        [["aa", "unused"], ["bb", "y"], ["NA", "x"], [None, "x"], [MISSING_FIELD, "x"]],
        "text text",
    )
    x[1][0].missing_policy = MissingPolicy(tokens=["NA"])
    y = table([["new", "bb"], ["new", "cc"]], "text categorical")
    r = compare(x, y, [[0, 1]], [])
    assert r["removed"] == ["c1"] and r["added"] == ["c0"]
    p = r["columns"][0]
    assert p["left"]["physical"] == 2 and p["left"]["policy"] == 1
    assert p["left"]["used"] == 2 and p["left"]["excluded"] == 3
    assert p["new"] == ["text cc"] and p["removed"] == ["text aa"]
    assert p["js"] == pytest.approx(0.5)


def test_missing_and_incompatible():
    a = table([[None, "x"], [None, "y"]], "decimal text")
    b = table([[1, 2]], "integer integer")
    p = compare(a, b, [[0, 0], [1, 1]], [])["columns"]
    assert "eligible" in p[0]["reason"]
    assert "Incompatible" in p[1]["reason"]


def test_alignment():
    a = table([["01", "a", 1], ["01", "b", 2], ["1", "c", 3]], "text text integer")
    b = table([["01", "a", 1], ["01", "b", 3], ["2", "c", 3]], "text text integer")
    pairs = [[0, 0], [1, 1], [2, 2]]
    assert compare(a, b, pairs, [0, 1])["alignment"] == {
        "added": 1,
        "removed": 1,
        "modified": 1,
        "unchanged": 1,
    }
    with pytest.raises(ImportErrorResponse, match="Duplicate"):
        compare(a, b, pairs, [0])
    with pytest.raises(ImportErrorResponse, match="Missing"):
        compare(table([[None]], "text"), b, [[0, 0]], [0])
    with pytest.raises(ImportErrorResponse, match="Incompatible"):
        compare(table([[1]], "integer"), table([["1"]], "text"), [[0, 0]], [0])
    with pytest.raises(ImportErrorResponse, match="once"):
        compare(a, b, [[0, 0], [0, 1]], [])


def test_classification():
    source = table(
        [
            ["a", 1, "a"],
            ["a", 1, "a"],
            ["a", None, "a"],
            ["b", 2, "b"],
            [None, 3, None],
        ],
        "text integer text",
    )
    r = ml(source, [1, 2])
    assert r["target_missing"] == 1 and r["usable"] == 4
    assert [g["count"] for g in r["distribution"]] == [3, 1]
    assert r["features"][0]["by_group"] == [1, 0]
    assert r["duplicate_excess"] == 1
    assert any("imbalance" in f["title"] for f in r["findings"])
    assert any(
        "leakage" in f["title"] and "does not establish" in f["action"]
        for f in r["findings"]
    )
    assert "Singleton" in r["splits"][0]
    r = ml(table([["a", 1], ["a", 1], ["b", 1], ["b", 2]], "text integer"), [1])
    assert r["conflicting_patterns"] == 1 and "stratified" in r["splits"][0]


def test_regression():
    s = table(
        [
            [i, i, i * 2, 1, f"2024-01-{i:02}", "a" if i % 2 else "b"]
            for i in range(1, 11)
        ],
        "integer integer integer integer date text",
    )
    result = ml(s, [1, 2, 3], "regression", temporal=4, group=5, identifier=1)
    assert result["median"] == pytest.approx(5.5)
    assert result["correlations"][0]["r"] == pytest.approx(1)
    assert "constant" in result["vif"]["reason"]
    assert any("earlier" in v for v in result["splits"])
    assert any("entire groups" in v for v in result["splits"])
    assert any("identifier" in f["title"] for f in result["findings"])
    assert "random" in ml(s, [1], "regression")["splits"][0]
    with pytest.raises(ImportErrorResponse):
        ml(s, [0])


def test_regression_median_extremes():
    for targets, expected in [
        ([1e-100, 2e-100, 1e308], 2e-100),
        ([1e308, 1e308], 1e308),
        ([-1e308, 1e308], 0.0),
    ]:
        source = table([[v, i] for i, v in enumerate(targets)], "decimal integer")
        assert ml(source, [1], "regression")["median"] == expected


def test_feature_flags():
    s = table(
        [
            [i % 2, 0 if i < 19 else 1, "id" + str(i), i if i < 19 else 1000, "x"]
            for i in range(20)
        ],
        "integer integer categorical integer mixed",
    )
    titles = " ".join(f["title"] for f in ml(s, [1, 2, 3, 4])["findings"])
    for phrase in (
        "Near constant",
        "High cardinality",
        "Outlier sensitivity",
        "Review feature type",
    ):
        assert phrase in titles


def test_vif():
    x = np.arange(10, dtype=float)
    y = np.array([1.0, 3, 4, 2, 7, 4, 8, 9, 3, np.nan])
    f = vif([x, y], ["x", "y"])
    assert f["complete"] == 9
    assert f["values"][0]["vif"] == pytest.approx(
        1 / (1 - np.corrcoef(x[:9], y[:9])[0, 1] ** 2)
    )
    assert "Singular" in vif([x, x * 2], ["x", "y"])["reason"]
    assert "Need" in vif([x[:2], y[:2]], ["x", "y"])["reason"]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "work")) as c:
        post(c, "sessions")
        yield c


def source(d):
    return {"dataset": d["id"], "version": d["active_version"]["id"]}


def stamp(c):
    return c.get("/api/v1/assessments/catalog").json()["stamp"]


def test_version_binding_and_read_only(client, monkeypatch):
    c = client
    a = add(c, b'[{"x":1,"y":2},{"x":2,"y":3}]')
    b = add(c, b'[{"x":1,"y":4},{"x":3,"y":5}]')
    config = {
        "stamp": stamp(c),
        "left": source(a),
        "right": source(b),
        "pairs": [[0, 0], [1, 1]],
        "keys": [0],
    }
    endpoint = "assessments/compare"
    after = commit(c, b, preview(c, b, "Renamed"))
    assert post(c, endpoint, **config).status_code == 409
    config["stamp"] = stamp(c)
    store = c.app.state.import_store
    before = store.files.total
    result = post(c, endpoint, **config)
    assert result.status_code == 200, result.text
    assert result.json()["report"]["columns"][0]["right"]["name"] == "x"
    assert result.json()["report"]["alignment"]["modified"] == 1
    response = post(
        c,
        "assessments/readiness",
        stamp=stamp(c),
        left=source(after),
        task="regression",
        features=[0],
        target=1,
    )
    assert response.status_code == 200, response.text
    assert response.json()["report"]["usable"] == 2
    assert store.files.total == before and stamp(c) == config["stamp"]
    assert (
        c.get("/api/v1/sessions/current").json()["dataset"]["active_version"]
        == after["active_version"]
    )
    with monkeypatch.context() as p:
        p.setattr(assessments, "MAX_CELLS", 7)
        assert post(c, endpoint, **config).status_code == 413
    forged = {**config, "right": {**source(b), "version": source(a)["version"]}}
    assert post(c, endpoint, **forged).status_code == 404
    c.cookies.clear()
    assert post(c, endpoint, **config).status_code == 401
    post(c, "sessions")
    config["stamp"] = stamp(c)
    assert post(c, endpoint, **config).status_code == 404


def test_type_role_missing_and_stale_during_analysis(client, monkeypatch):
    c = client
    a = add(c, b'[{"code":"001","n":1}]')
    b = add(c, b'[{"amount":1,"n":2}]')
    config = {
        "stamp": stamp(c),
        "left": source(a),
        "right": source(b),
        "pairs": [[0, 0]],
    }
    endpoint = "assessments/compare"
    p = post(c, endpoint, **config).json()["report"]["columns"][0]
    assert (
        p["left"]["type"] != p["right"]["type"]
        and p["left"]["role"] != p["right"]["role"]
    )
    original = assessments.compare

    def switch(*args):
        post(
            c,
            "catalog",
            action="switch",
            left=b["id"],
            left_version=b["initial_version_id"],
            target=a["id"],
        )
        return original(*args)

    monkeypatch.setattr(assessments, "compare", switch)
    assert post(c, endpoint, **config).status_code == 409


def test_missing_policy_target_and_empty():
    a = table([["x", 1], ["NA", 2], [None, 3]], "text integer")
    a[1][0].missing_policy = MissingPolicy(tokens=["NA"])
    r = ml(a, [1])
    assert r["target_missing"] == 2 and r["usable"] == 1
    with pytest.raises(ImportErrorResponse, match="no rows"):
        ml(table([], "text integer"), [1])
    p = compare(table([], "text"), a, [[0, 0]], [])["columns"][0]
    assert p["js"] is None and p["new_count"] == 1
