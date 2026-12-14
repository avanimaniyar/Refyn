from collections import Counter
from dataclasses import replace
from time import perf_counter

import pytest
from test_history import commit, navigate, review
from test_ingestion import API, MUTATION, upload
from test_pipeline import check, export
from test_storage_sessions import token
from test_transformations import preview, target

pytest_plugins = ["test_ingestion"]


def post(c, path, **data):
    return c.post(f"{API}/{path}", headers=MUTATION, json=data)


def add(c, raw):
    p = upload(c, "example.json", raw).json()
    return post(
        c,
        "datasets/import/confirm",
        add=True,
        revision=p["revision"],
        staged_import_id=p["staged_import_id"],
    ).json()


def base(d):
    return {"left": d["id"], "left_version": d["active_version"]["id"]}


def relation(a, b, kind="inner", **extra):
    return {
        **base(a),
        "right": b["id"],
        "right_version": b["active_version"]["id"],
        "name": "Result",
        "kind": kind,
        "pairs": [[0, 0]],
        **extra,
    }


def read(c, d):
    return [
        r.values for r in c.app.state.import_store.read_version(token(c), d["id"]).rows
    ]


@pytest.mark.parametrize("kind", ["inner", "left", "right", "full"])
def test_join_reference(client, kind):
    b = add(
        client,
        b'[{"k":"001","v":2},{"k":"001","v":2},{"k":"1","v":1},{"k":null,"v":2}]',
    )
    right = read(client, b)
    a = add(
        client,
        b'[{"k":"001","v":2},{"k":"001","v":2},{"k":"001","v":1},{"k":null,"v":2}]',
    )
    left = read(client, a)
    expected = [x + y for x in left for y in right if None not in x and x == y]
    if kind in ("left", "full"):
        expected.extend(x + (None, None) for x in left if None in x or x not in right)
    if kind in ("right", "full"):
        expected.extend((None, None) + y for y in right if None in y or y not in left)
    spec = relation(a, b, kind, pairs=[[0, 0], [1, 1]])
    info = post(client, "relations", **spec).json()
    assert info["expansion"] and info["rows"] == len(expected)
    assert info["left"] == {
        "matched": 2,
        "unmatched": 2,
        "missing": 1,
        "duplicates": 1,
        "unique": False,
    }
    result = post(client, "relations", **spec, apply=True).json()
    assert result["lineage"] == spec
    assert Counter(read(client, result)) == Counter(expected)
    store = client.app.state.import_store
    assert (
        store.versions.size(
            store.owned(token(client)).active.path,
            store.owned_dataset(token(client), result["id"])[2].versions[0],
        )
        == info["bytes"]
    )
    path = f"{API}/datasets/{result['id']}/exports"
    assert client.get(path).json()["replay_unsupported"]
    assert client.get(path + "/replay").status_code == 422
    assert client.get(path + "/data?format=json").status_code == 200
    workflow = client.get(
        f"{API}/transformations/workflow", params=target(result)
    ).json()
    assert workflow["project"]["lineage"] == spec and workflow["unsupported"]
    commit(client, result, preview(client, result, "New key"))


def test_switch_history_and_isolation(client):
    a = add(client, b'[{"k":"A"}]')
    a = commit(client, a, preview(client, a, "First"))
    b = add(client, b'[{"k":"B"}]')
    b = commit(client, b, preview(client, b, "Second"))
    assert navigate(client, a, "undo").status_code == 404
    assert (
        post(client, "catalog", **base(b), action="switch", target=a["id"]).status_code
        == 204
    )
    assert (
        post(
            client, "catalog", **base(b), action="remove", target=b["id"], confirm=True
        ).status_code
        == 409
    )
    back = navigate(client, a, "undo").json()
    assert back["can_redo"]
    assert (
        post(
            client, "catalog", **base(back), action="switch", target=b["id"]
        ).status_code
        == 204
    )
    assert read(client, b) == [("B",)]
    assert (
        post(client, "catalog", **base(b), action="switch", target=a["id"]).status_code
        == 204
    )
    again = navigate(client, back, "redo").json()
    assert again["active_version"] == a["active_version"]
    assert (
        post(
            client, "catalog", **base(again), action="remove", target=a["id"]
        ).status_code
        == 409
    )
    client.cookies.clear()
    post(client, "sessions")
    other = add(client, b'[{"k":"C"}]')
    assert post(client, "relations", **relation(other, b)).status_code == 422
    assert (
        post(
            client, "catalog", **base(other), action="switch", target=a["id"]
        ).status_code
        == 404
    )


def test_append_and_exact_types(client):
    b = add(client, b'[{"x":9007199254740993,"code":"001"}]')
    a = add(client, b'[{"code":"002","x":9007199254740992}]')
    assert (
        post(client, "relations", **relation(a, b, "append"), apply=True).status_code
        == 422
    )
    assert (
        post(
            client,
            "relations",
            **relation(a, b, "append", pairs=[[0, 0], [1, 1]]),
            apply=True,
        ).status_code
        == 422
    )
    r = post(
        client,
        "relations",
        **relation(a, b, "append", pairs=[[0, 1], [1, 0]]),
        apply=True,
    ).json()
    assert read(client, r) == [("002", 9007199254740992), ("001", 9007199254740993)]


def test_limits(client):
    raw = b"[" + b",".join([b'{"k":1}'] * 500) + b"]"
    b = add(client, raw)
    a = add(client, raw)
    store = client.app.state.import_store
    before = store.files.total
    start = perf_counter()
    info = post(client, "relations", **relation(a, b)).json()
    print("250k expansion preflight ms", 1000 * (perf_counter() - start))
    assert info["rows"] == 250000 and info["issues"]
    assert post(client, "relations", **relation(a, b), apply=True).status_code == 422
    store.limits = store.files.limits = replace(store.limits, session_bytes=before + 50)
    assert (
        post(client, "relations", **relation(a, b, "append"), apply=True).status_code
        == 422
    )
    assert upload(client, "test.json", raw).status_code == 413
    assert store.files.total == before


def test_names_replacement_and_removal(client):
    b = add(client, b'[{"x":"001"}]')
    a = add(client, b'[{"x":1}]')
    assert (
        post(
            client, "catalog", **base(a), action="rename", target=a["id"], name="Orders"
        ).status_code
        == 204
    )
    assert (
        client.get(f"{API}/sessions/current").json()["dataset"]["display_name"]
        == "Orders"
    )
    spec = relation(a, b)
    assert post(client, "relations", **spec).json()["issues"]
    spec["right_version"] = a["active_version"]["id"]
    assert post(client, "relations", **spec, apply=True).status_code == 409
    p = upload(client, "new.json", b'[{"n":2}]').json()
    assert p["replacing_name"] == "Orders"
    new = post(
        client,
        "datasets/import/confirm",
        replace=True,
        revision=p["revision"],
        staged_import_id=p["staged_import_id"],
    ).json()
    assert (
        post(
            client,
            "catalog",
            **base(new),
            action="remove",
            target=new["id"],
            confirm=True,
        ).status_code
        == 204
    )
    assert [d["id"] for d in client.get(f"{API}/catalog").json()] == [b["id"]]
    assert read(client, b) == [("001",)]


def test_mixed_keys(client):
    b = add(client, b'[{"k":1},{"k":"01"},{"k":true},{"k":null}]')
    a = add(client, b'[{"k":true},{"k":"1"},{"k":1},{"k":null}]')
    result = post(client, "relations", **relation(a, b), apply=True).json()
    assert [(type(x), type(y)) for x, y in read(client, result)] == [
        (bool, bool),
        (int, int),
    ]


def test_derived_pipeline_validation_and_analytics(client):
    b = add(client, b'[{"k":"001","x":4}]')
    a = add(client, b'[{"k":"001","x":3}]')
    d = post(client, "relations", **relation(a, b), apply=True).json()
    root = f"{API}/datasets/{d['id']}"
    params = {"version_id": d["initial_version_id"]}
    assert (
        client.get(root + "/analytics/summary", params=params).json()["total_rows"] == 1
    )
    assert (
        client.post(
            root + "/quality/validate",
            params=params,
            headers=MUTATION,
            json={"column": "k", "kind": "required"},
        ).status_code
        == 200
    )
    edited = commit(client, d, preview(client, d, "Key"))
    project = export(client, edited)["project"]
    assert project["recipe"]["derived_input"] == d["lineage"]
    assert not check(client, edited, project)["errors"]
    step = project["recipe"]["steps"][0]
    step["parameters"]["new_name"] = "Order"
    applied = commit(
        client, edited, review(client, edited, "pipeline", project["recipe"])
    )
    assert applied["active_version"]["column_schema"][0]["name"] == "Order"
    assert (
        client.get(
            f"{API}/transformations/workflow",
            params={**target(applied), "artifact": "script"},
        ).status_code
        == 422
    )
