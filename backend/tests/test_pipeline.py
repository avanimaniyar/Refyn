import csv
import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install, query
from test_exports import ATTACK, applied, run_bundle
from test_history import commit, navigate, review
from test_transformations import ENDPOINT, target

from app.exports.pandas_code import BLOCKED, HANDLERS
from app.main import create_app
from app.transformations.catalog import OPERATIONS

SOURCE = b'[{"x":1,"y":2},{"x":3,"y":4}]'


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "store")) as c:
        c.post(f"{API}/sessions", headers=MUTATION)
        yield c


def export(c, d, artifact="project"):
    r = c.get(f"{ENDPOINT}/workflow", params={**target(d), "artifact": artifact})
    assert r.status_code == 200, r.text
    return r.json()


def check(c, d, p):
    r = c.post(
        f"{ENDPOINT}/compatibility",
        json={**target(d), "operation": "pipeline", "parameters": p},
        headers=MUTATION,
    )
    assert r.status_code == 200, r.text
    return r.json()


def fail(c, d, p):
    r = c.post(
        f"{ENDPOINT}/preview",
        json={**target(d), "operation": "pipeline", "parameters": p},
        headers=MUTATION,
    )
    assert r.status_code == 422, r.text


def step(op, **p):
    return {
        "operation": op,
        "schema_version": OPERATIONS[op].info.schema_version,
        "parameters": p,
    }


def test_roundtrip(client, tmp_path):
    c = client
    d = install(c, "input.json", SOURCE)
    d = applied(c, d, "rename_column", {"column_name": "x", "new_name": "a"})
    d = applied(
        c,
        d,
        "derive_column",
        {
            "column_name": "a",
            "name": "sum",
            "method": "add",
            "other": query(c, d).json()["columns"][1]["id"],
        },
    )
    project = export(c, d)["project"]
    assert project["evidence"][1]["impact"]
    p = project["recipe"]
    assert p["steps"][1]["parameters"]["other"] == "y"
    source = SOURCE.replace(b'"y"', b'"z"')
    d = install(c, "second.json", source, replace=True)
    assert check(c, d, project)["errors"]
    p["bindings"] = {"y": "z"}
    assert not check(c, d, project)["errors"]
    p["steps"].reverse()
    assert check(c, d, p)["errors"]
    fail(c, d, p)
    p["steps"].reverse()
    p["steps"][1]["parameters"]["name"] = "total"
    p["rules"] = [{"column": "total", "kind": "range", "low": "4"}]
    v = review(c, d, "pipeline", p)
    assert v["summary"]["Checks"][0]["violations"] == 1
    assert len(query(c, d).json()["columns"]) == 2
    new = commit(c, d, v)
    assert query(c, new).json()["rows"][0]["cells"][-1]["text"] == "3"
    assert len(export(c, new)["project"]["recipe"]["steps"]) == 2
    run_bundle(c, new, source, tmp_path / "bundle")
    assert navigate(c, new, "undo").json()["active_version"] == d["active_version"]


def test_reuse(client):
    c = client
    d = install(c, "first.json", SOURCE)
    d = applied(
        c,
        d,
        "derive_column",
        {
            "column_name": "x",
            "method": "minmax",
            "name": "scaled",
            "allow_rounding": True,
        },
    )
    p = export(c, d)["project"]["recipe"]
    d = install(c, "second.json", SOURCE.replace(b":3", b":5"), replace=True)
    for fit, want in [("reuse", "2"), ("refit", "1")]:
        p["steps"][0]["fit"] = fit
        v = review(c, d, "pipeline", p)
        d = commit(c, d, v)
        assert query(c, d).json()["rows"][1]["cells"][-1]["text"] == want


def test_atomic(client):
    c = client
    d = install(c, "first.json", SOURCE)
    p = export(c, d)["project"]["recipe"]
    before = query(c, d).json()
    p["steps"] = [
        step("rename_column", column_id="x", new_name="a"),
        step("derive_column", column_id="a", name="b", method="divide", constant="0"),
    ]
    fail(c, d, p)
    assert query(c, d).json() == before
    p["steps"][1]["enabled"] = False
    assert review(c, d, "pipeline", p)["has_changes"]
    p["steps"][0]["bound"] = True
    assert check(c, d, p)["errors"]
    fail(c, d, p)
    p["steps"][0]["schema_version"] = 999
    assert check(c, d, p)["errors"]


@pytest.mark.parametrize("kind", ["script", "notebook"])
def test_code(client, tmp_path, kind):
    c = client
    d = install(c, "input.json", SOURCE)
    d = applied(c, d, "rename_column", {"column_name": "x", "new_name": ATTACK})
    d = applied(
        c,
        d,
        "derive_column",
        {
            "column_name": ATTACK,
            "method": "standard",
            "allow_rounding": True,
            "name": "score",
        },
    )
    text = export(c, d, kind)["content"]
    if kind == "notebook":
        notebook = json.loads(text)
        assert notebook["nbformat"] == 4
        code = [cell for cell in notebook["cells"] if cell["cell_type"] == "code"]
        assert all(cell["outputs"] == [] for cell in code)
        text = "\n".join(cell["source"] for cell in code)
    (tmp_path / "input.json").write_bytes(SOURCE)
    (tmp_path / "run.py").write_text(text, encoding="utf8")
    result = subprocess.run(
        [sys.executable, "-I", "run.py", "input.json", "prepared.csv"],
        cwd=tmp_path,
        timeout=30,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "injected").exists()
    with (tmp_path / "prepared.csv").open(encoding="utf8") as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == ATTACK
    assert rows[1:] == [
        [cell["text"] for cell in row["cells"]] for row in query(c, d).json()["rows"]
    ]


def test_private_labels(client):
    d = install(client, "input.json", b'[{"label":"private-row"}]')
    p = export(client, d)["project"]["recipe"]
    p["steps"] = [step("rename_column", column_id="label", new_name="segment")]
    d = commit(client, d, review(client, d, "pipeline", p))
    assert "private-row" not in json.dumps(export(client, d))
    assert (
        "private-row"
        not in client.get(f"{API}/datasets/{d['id']}/exports/quality-report").text
    )


def test_coverage():
    assert set(OPERATIONS) == set(HANDLERS) | BLOCKED


def test_bound_rows_and_drift(client):
    d = install(client, "input.json", SOURCE)
    p = export(client, d)["project"]["recipe"]
    p["steps"] = [
        step(
            "treat_outliers",
            column_id="x",
            method="iqr",
            treatment="remove",
            scope="selected",
            row_ids=["a" * 32],
        )
    ]
    assert "dataset-bound" in check(client, d, p)["errors"][0]
    fail(client, d, p)
    p["steps"] = []
    p["inputs"][0].update(role="other", missing=5)
    assert len(check(client, d, p)["warnings"]) >= 2
    p["inputs"][0]["logical_type"] = "text"
    assert check(client, d, p)["errors"]
    p["extra"] = "unknown"
    assert (
        client.post(
            f"{ENDPOINT}/compatibility",
            json={**target(d), "operation": "pipeline", "parameters": p},
            headers=MUTATION,
        ).status_code
        == 422
    )


def test_unseen_and_no_silent_skip(client):
    d = install(client, "input.json", b'[{"x":"AA"},{"x":"BB"}]')
    d = applied(
        client,
        d,
        "derive_column",
        {"column_name": "x", "method": "one_hot", "name": "flag"},
    )
    p = export(client, d)["project"]["recipe"]
    p["steps"][0]["fit"] = "reuse"
    d = install(client, "second.json", b'[{"x":"AA"},{"x":"CC"}]', replace=True)
    assert any("vocabulary" in message for message in check(client, d, p)["warnings"])
    fail(client, d, p)
    p["steps"][0]["fit"] = "refit"
    p["rules"] = [{"column": "x", "kind": "required"}]
    d = commit(client, d, review(client, d, "pipeline", p))
    assert export(client, d)["unsupported"]
    assert (
        client.get(
            f"{ENDPOINT}/workflow", params={**target(d), "artifact": "script"}
        ).status_code
        == 422
    )


def test_group_secondary_bindings(client):
    d = install(client, "first.json", b'[{"x":1,"y":"A"},{"x":null,"y":"A"}]')
    recipe = export(client, d)["project"]["recipe"]
    recipe["steps"] = [
        step(
            "group_impute",
            column_id="x",
            groups=["y"],
            method="mean",
            minimum=1,
            missing_keys="leave",
            fallback="leave",
            indicator="gap",
        )
    ]
    recipe["bindings"] = {"y": "group"}
    d = install(
        client,
        "second.json",
        b'[{"x":3,"group":"A"},{"x":null,"group":"A"}]',
        replace=True,
    )
    assert check(client, d, recipe)["lineage"][0]["outputs"] == ["gap"]
    d = commit(client, d, review(client, d, "pipeline", recipe))
    assert query(client, d).json()["rows"][1]["cells"][0]["text"] == "3"


def test_multi_step_csv_export(client, tmp_path):
    source = b"price,area\n1, North \n, North \n3,South\n"
    d = install(client, "input.csv", source)
    p = export(client, d)["project"]["recipe"]
    p["steps"] = [
        step("clean_text", column_id="area", method="trim"),
        step("convert_placeholders", column_id="price", match="empty"),
        step("fill_missing", column_id="price", method="median"),
        step("derive_column", column_id="area", method="one_hot", name="area_code"),
        step(
            "derive_column",
            column_id="price",
            method="add",
            constant="5",
            name="plus_five",
        ),
    ]
    d = commit(client, d, review(client, d, "pipeline", p))
    text = export(client, d, "script")["content"]
    (tmp_path / "source.csv").write_bytes(source)
    (tmp_path / "workflow.py").write_text(text, encoding="utf8")
    result = subprocess.run(
        [sys.executable, "-I", "workflow.py", "source.csv", "result.csv"],
        cwd=tmp_path,
        timeout=30,
        check=False,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    with (tmp_path / "result.csv").open(encoding="utf8") as f:
        rows = list(csv.reader(f))
    assert rows[1:] == [
        [cell["text"] for cell in row["cells"]]
        for row in query(client, d).json()["rows"]
    ]
