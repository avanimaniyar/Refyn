import base64
import json
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_history import commit
from test_relations import add, post, relation
from test_transformations import preview

from app import sql_worker
from app.api import sql
from app.main import create_app


@pytest.fixture
def workspace(tmp_path):
    with TestClient(create_app(tmp_path / "sql")) as c:
        post(c, "sessions")
        yield c
        assert not sql.jobs


def schema(c):
    r = post(c, "sql/schema", request_id=uuid4().hex)
    assert r.status_code == 200, r.text
    return r.json()


def run(c, s, q, ticket=None):
    return post(
        c,
        "sql/run",
        request_id=ticket or uuid4().hex,
        sql=q,
        versions=s["versions"],
        active=s["active"],
    )


def test_analysis(workspace):
    c = workspace
    right = add(
        c, b'[{"k":"001","label":"A"},{"k":"002","label":"B"},{"k":"004","label":"D"}]'
    )
    left = add(
        c, b'[{"k":"001","n":1},{"k":"001","n":2},{"k":"002","n":7},{"k":"003","n":0}]'
    )
    s = schema(c)
    b, a = [t["table"] for t in s["tables"]]
    assert a != b
    q = f"""WITH totals AS (SELECT k,SUM(n) AS total FROM {a} WHERE n>0 GROUP BY k HAVING SUM(n)>1)
    SELECT label,CASE WHEN total>5 THEN 'high' ELSE 'low' END AS band,
    RANK() OVER (ORDER BY total DESC) AS place
    FROM totals INNER JOIN {b} USING(k)
    WHERE k IN (SELECT DISTINCT k FROM {a}) ORDER BY place LIMIT 2"""
    response = run(c, s, q)
    assert response.json()["rows"] == [["B", "high", "1"], ["A", "low", "2"]], (
        response.text
    )
    for kind, count in (("LEFT", 4), ("RIGHT", 4), ("FULL", 5)):
        assert run(c, s, f"SELECT count(*) FROM {a} {kind} JOIN {b} USING(k)").json()[
            "rows"
        ] == [[str(count)]]
    result = post(c, "relations", **relation(left, right), apply=True).json()
    assert run(c, s, q).status_code == 409
    combined = schema(c)
    derived = combined["tables"][-1]["table"]
    assert run(c, combined, "SELECT sum(n) FROM " + derived).json()["rows"] == [["10"]]
    commit(c, result, preview(c, result, "Identifier"))
    assert run(c, combined, q).status_code == 409
    current = schema(c)
    assert current["versions"][left["id"]] == left["initial_version_id"]
    assert current["versions"][right["id"]] == right["initial_version_id"]
    assert run(c, current, q).json()["rows"][0] == ["B", "high", "1"]


def test_conversion_and_export(workspace):
    c = workspace
    add(
        c,
        b'[{"code":"001","n":123456789012345678.123456789,"day":"2024-01-02","x":"=1","y":1},{"code":"002","n":null,"day":null,"x":"ok","y":"other"}]',
    )
    s = schema(c)
    t = s["tables"][0]
    r = run(
        c, s, 'SELECT code,n,day,x AS "=head",y FROM ' + t["table"] + " ORDER BY code"
    )
    assert r.json()["rows"][0] == [
        "001",
        "123456789012345678.123456789",
        "2024-01-02",
        "=1",
        "1",
    ], r.text
    assert r.json()["rows"][1][1:3] == [None, None]
    csv = base64.b64decode(r.json()["csv"])
    assert b"'=head" in csv and b"'=1" in csv
    assert t["columns"][-1]["warnings"]
    assert schema(c)["history"] == r.json()["history"]


def test_conversion_limits():
    values = [{"type": "Decimal", "value": "0." + "1" * 39}]
    typ, warnings = sql_worker.convert({"logical_type": "decimal"}, values)
    assert typ == "VARCHAR" and warnings
    values = [None, {"type": "missing_field"}, "NA", "  ", "abc"]
    _, warnings = sql_worker.convert(
        {
            "logical_type": "text",
            "missing_policy": {"tokens": ["NA"], "whitespace": True},
        },
        values,
    )
    assert values == [None, None, None, None, "abc"] and warnings


@pytest.mark.parametrize(
    "q",
    [
        "select * from read_csv('synthetic.csv')",
        "select * from 'https://example.invalid/example.csv'",
        "select * from glob('*.csv')",
        "select * from duckdb_settings()",
        "select * from information_schema.tables",
        "ATTACH ':memory:' AS other",
        "INSTALL httpfs",
        "LOAD httpfs",
        "SET threads=4",
        "SET enable_external_access=true",
        "SELECT 1; SELECT 2",
        "CREATE TABLE x AS SELECT 1",
        "COPY (SELECT 1) TO 'synthetic.csv'",
        "PRAGMA version",
        "SELECT current_setting('threads')",
        "SELECT query('select 1')",
        "WITH x AS (SELECT * FROM read_json('synthetic.json')) SELECT * FROM x",
        "select * from range(10)",
        "select * from sqlite_master",
    ],
)
def test_restricted(q):
    with pytest.raises(sql_worker.Rejected):
        sql_worker.execute({"tables": [], "sql": q})


def test_ownership_and_hosted(workspace, monkeypatch):
    c = workspace
    add(c, b'[{"a":1}]')
    first = schema(c)
    q = "select * from " + first["tables"][0]["table"]
    c.cookies.clear()
    assert run(c, first, q).status_code == 401
    post(c, "sessions")
    add(c, b'[{"b":2}]')
    assert run(c, first, q).status_code == 409
    s = schema(c)
    assert not s["history"]
    assert run(c, s, q).status_code == 422
    monkeypatch.setenv("REFYN_PROFILE", "hosted")
    assert run(c, s, q).status_code == 403


def test_limits(workspace, monkeypatch):
    c = workspace
    add(c, json.dumps([{"n": i} for i in range(510)]).encode())
    s = schema(c)
    table = s["tables"][0]["table"]
    result = run(c, s, "SELECT * FROM " + table).json()
    assert result["truncated"] and len(result["rows"]) == 500
    assert run(c, s, "SELECT " + ",".join(["1"] * 65)).status_code == 422
    monkeypatch.setattr(sql, "MAX_INPUT", 50)
    assert run(c, s, "select 1").status_code == 413


def test_timeout_cancel_cleanup(workspace, monkeypatch):
    c = workspace
    add(c, json.dumps([{"n": i} for i in range(2000)]).encode())
    s = schema(c)
    table = s["tables"][0]["table"]
    q = f"SELECT sum(a.n*b.n+c.n) FROM {table} a CROSS JOIN {table} b CROSS JOIN {table} c"
    with monkeypatch.context() as patch:
        patch.setattr(sql, "TIMEOUT", 0.05)
        assert run(c, s, q).status_code == 408
    assert not sql.jobs
    ticket = uuid4().hex
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(run, c, s, q, ticket)
        for _ in range(300):
            with sql.guard:
                job = next(iter(sql.jobs.values()), None)
                if job and job.process:
                    break
            time.sleep(0.01)
        assert job and job.process
        assert run(c, s, "select 1").status_code == 429
        assert post(c, "sql/cancel", request_id=ticket).status_code == 204
        assert pending.result(timeout=5).json()["error"]["code"] == "SQL_CANCELLED"
        assert job.process.poll() is not None and not sql.jobs
    assert run(c, s, "select 42").json()["rows"] == [["42"]]


def test_limits_are_locked(monkeypatch):
    import duckdb

    original = sql_worker.inspect_sql

    def verify(db, query, names):
        settings = dict(
            db.execute("SELECT name, value FROM duckdb_settings()").fetchall()
        )
        for key in (
            "enable_external_access",
            "allow_community_extensions",
            "allow_unsigned_extensions",
            "autoload_known_extensions",
            "autoinstall_known_extensions",
            "python_enable_replacements",
        ):
            assert settings[key] == "false"
        assert settings["lock_configuration"] == "true"
        assert settings["threads"] == "1"
        assert settings["memory_limit"].startswith("91.5")
        assert settings["max_temp_directory_size"].startswith("0 ")
        with pytest.raises(duckdb.Error):
            db.execute("SET memory_limit='2GB'")
        original(db, query, names)

    monkeypatch.setattr(sql_worker, "inspect_sql", verify)
    assert sql_worker.execute({"tables": [], "sql": "select 1"})["rows"] == [["1"]]


def test_append_and_bytes(workspace):
    c = workspace
    a = add(c, json.dumps([{"k": "x" * 2000} for _ in range(150)]).encode())
    b = add(c, json.dumps([{"k": "y" * 2000} for _ in range(150)]).encode())
    d = post(c, "relations", **relation(b, a, kind="append"), apply=True).json()
    s = schema(c)
    table = next(t["table"] for t in s["tables"] if t["id"] == d["id"])
    result = run(c, s, "select k from " + table).json()
    assert result["truncated"] and 0 < len(result["rows"]) < 300
    assert run(c, s, "select count(*) from " + table).json()["rows"] == [["300"]]


def test_inflight_switch(workspace, monkeypatch):
    c = workspace
    a = add(c, b'[{"k":"a"}]')
    b = add(c, b'[{"k":"b"}]')
    s = schema(c)
    original = sql.invoke

    def switch(job, data):
        response = original(job, data)
        assert (
            post(
                c,
                "catalog",
                action="switch",
                target=a["id"],
                left=b["id"],
                left_version=b["initial_version_id"],
            ).status_code
            == 204
        )
        return response

    monkeypatch.setattr(sql, "invoke", switch)
    assert run(c, s, "select 1").status_code == 409


def test_readable_aliases():
    keys = {"abcdef01": None, "abcdef02": None}
    assert (
        sql.table_alias("Sales 2026.csv", "abcdef01", keys) == "d_sales_2026_abcdef01"
    )
    assert (
        sql.table_alias("sales-2026.json", "abcdef02", keys) == "d_sales_2026_abcdef02"
    )
    assert sql.table_alias("!!!", "abcdef01", keys) == "d_dataset_abcdef01"
