"""One isolated invocation. Input is a bounded copy of authorized snapshot lines."""

import json
import re
import sys
from decimal import Decimal, InvalidOperation

MIB = 1024**2
ROWS = 500
RESULT_BYTES = 512 * 1024
FUNCTIONS = frozenset(
    [
        "count",
        "count_star",
        "sum",
        "avg",
        "min",
        "max",
        "median",
        "stddev",
        "stddev_samp",
        "stddev_pop",
        "variance",
        "var_pop",
        "var_samp",
        "corr",
        "covar_pop",
        "covar_samp",
        "quantile_cont",
        "quantile_disc",
        "approx_count_distinct",
        "first",
        "last",
        "any_value",
        "arg_min",
        "arg_max",
        "bool_and",
        "bool_or",
        "row_number",
        "rank",
        "dense_rank",
        "percent_rank",
        "cume_dist",
        "ntile",
        "lead",
        "lag",
        "first_value",
        "last_value",
        "nth_value",
        "abs",
        "ceil",
        "ceiling",
        "floor",
        "round",
        "sqrt",
        "pow",
        "power",
        "ln",
        "log",
        "sign",
        "greatest",
        "least",
        "coalesce",
        "nullif",
        "length",
        "lower",
        "upper",
        "trim",
        "ltrim",
        "rtrim",
        "substr",
        "substring",
        "concat",
        "concat_ws",
        "starts_with",
        "ends_with",
        "contains",
        "replace",
        "left",
        "right",
        "year",
        "month",
        "day",
        "date_part",
        "date_trunc",
        "date_diff",
        "strftime",
        "+",
        "-",
        "*",
        "/",
        "//",
        "%",
        "^",
        "||",
        "~~",
        "!~~",
        "~~*",
        "!~~*",
    ]
)
TYPES = frozenset(
    [
        "varchar",
        "text",
        "string",
        "bool",
        "boolean",
        "tinyint",
        "smallint",
        "int",
        "integer",
        "bigint",
        "hugeint",
        "decimal",
        "numeric",
        "double",
        "float",
        "real",
        "date",
        "time",
        "timestamp",
    ]
)
NODES = frozenset(
    [
        "SELECT_NODE",
        "SET_OPERATION_NODE",
        "BASE_TABLE",
        "JOIN",
        "SUBQUERY",
        "EMPTY",
        "ORDER_MODIFIER",
        "LIMIT_MODIFIER",
        "DISTINCT_MODIFIER",
        "ORDER_DEFAULT",
        "ASCENDING",
        "DESCENDING",
    ]
)
CLASSES = frozenset(
    [
        "FUNCTION",
        "WINDOW",
        "COLUMN_REF",
        "CONSTANT",
        "STAR",
        "COMPARISON",
        "CONJUNCTION",
        "CASE",
        "CAST",
        "TYPE",
        "OPERATOR",
        "BETWEEN",
        "SUBQUERY",
    ]
)


class Rejected(Exception):
    pass


def inspect_tree(node, allowed):
    if isinstance(node, list):
        for child in node:
            inspect_tree(child, allowed)
    if not isinstance(node, dict):
        return
    kind = node.get("type")
    category = node.get("class")
    if category and category not in CLASSES:
        raise Rejected("Unsupported expression.")
    if not category and kind and kind not in NODES:
        raise Rejected("Only SELECT, joins and analytical subqueries are supported.")
    if node.get("catalog") or node.get("schema") or node.get("sample"):
        raise Rejected("Use unqualified workspace names.")
    if (
        category in ("FUNCTION", "WINDOW")
        and node["function_name"].lower() not in FUNCTIONS
    ):
        raise Rejected("Function is outside the analytical allowlist.")
    if category == "TYPE" and node["type_name"].lower() not in TYPES:
        raise Rejected("Unsupported cast type.")
    if kind == "BASE_TABLE" and (
        node["table_name"].lower() not in allowed
        or node.get("schema_name")
        or node.get("catalog_name")
        or node.get("at_clause")
    ):
        raise Rejected("Select a table from the workspace schema.")
    if "cte_map" in node:
        allowed = allowed.copy()
        for entry in node["cte_map"]["map"]:
            inspect_tree(entry["value"], allowed)
            allowed.add(entry["key"].lower())
    for key, value in node.items():
        if key != "cte_map":
            inspect_tree(value, allowed)


def inspect_sql(db, sql, names):
    statements = db.extract_statements(sql)
    if len(statements) != 1 or statements[0].type.name != "SELECT":
        raise Rejected("Enter one read-only SELECT statement.")
    ast = json.loads(db.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()[0])
    if ast.get("error") or len(ast.get("statements", [])) != 1:
        raise Rejected("Cannot verify this query.")
    inspect_tree(ast["statements"], names)


def restrict_process():
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (1024 * MIB, 1024 * MIB))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        return
    if sys.platform != "win32":
        raise Rejected("Local SQL requires Windows x64 or Linux x64.")
    import ctypes as ct
    from ctypes import wintypes as wt

    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on 64-bit Windows.
    class Limits(ct.Structure):
        _fields_ = [
            ("times", ct.c_int64 * 2),
            ("flags", wt.DWORD),
            ("working", ct.c_size_t * 2),
            ("active", wt.DWORD),
            ("affinity", ct.c_size_t),
            ("priority", wt.DWORD),
            ("scheduling", wt.DWORD),
            ("io", ct.c_uint64 * 6),
            ("memory", ct.c_size_t),
            ("remaining", ct.c_size_t * 3),
        ]

    api = ct.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.restype = wt.HANDLE
    api.SetInformationJobObject.argtypes = [wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD]
    api.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    limits = Limits()
    limits.flags = 0x100 | 0x8
    limits.active = 1
    limits.memory = 512 * MIB
    job = api.CreateJobObjectW(None, None)
    if (
        ct.sizeof(limits) != 144
        or not job
        or not api.SetInformationJobObject(job, 9, ct.byref(limits), ct.sizeof(limits))
        or not api.AssignProcessToJobObject(job, wt.HANDLE(-1))
    ):
        raise Rejected("Cannot establish the SQL process limit.")


def convert(column, values):
    logical = column["logical_type"]
    policy = column.get("missing_policy") or {}
    warnings = set()
    tags = set()
    for i, v in enumerate(values):
        if isinstance(v, dict):
            if v["type"] == "missing_field":
                warnings.add("Absent fields become NULL.")
                values[i] = None
                continue
            tags.add(v["type"])
            v = v["value"]
            values[i] = v if isinstance(v, str) else json.dumps(v)
        elif isinstance(v, str) and (
            (policy.get("empty") and not v)
            or (policy.get("whitespace") and v.isspace())
            or v in policy.get("tokens", [])
        ):
            values[i] = None
            warnings.add("Policy exclusions become NULL.")
        elif v is not None:
            tags.add(type(v).__name__)
            values[i] = str(v)
    present = [v for v in values if v is not None]
    sql_type = "VARCHAR"
    role = (column.get("type_evidence") or {}).get("role")
    if role == "identifier" or (
        logical in ("integer", "decimal")
        and any(re.match(r"^[+-]?0\d", v) for v in present)
    ):
        warnings.add("Identifier retained as text.")
    elif logical in ("mixed", "uncertain") or tags & {"time", "timedelta"}:
        warnings.add("Text projection loses physical type distinctions.")
    elif logical in ("integer", "decimal"):
        try:
            nums = [Decimal(v) for v in present]
            if any(not n.is_finite() for n in nums):
                raise InvalidOperation
            scale = max([0] + [-n.as_tuple().exponent for n in nums])
            whole = max([0] + [n.adjusted() + 1 for n in nums if n])
            if scale + whole > 38:
                warnings.add("Beyond DECIMAL(38) precision or scale. Kept as text.")
            elif logical == "integer" and not scale and whole <= 18:
                sql_type = "BIGINT"
            else:
                sql_type = f"DECIMAL(38,{scale})"
            if "float" in tags:
                warnings.add("Floating values use shortest decimal text.")
            if "str" in tags and sql_type != "VARCHAR":
                warnings.add("Numeric text normalized for SQL.")
        except InvalidOperation:
            warnings.add("Nonstandard or nonfinite numbers retained as text.")
    elif logical == "boolean" and all(v.lower() in ("true", "false") for v in present):
        sql_type = "BOOLEAN"
    elif logical in ("date", "datetime"):
        if all(
            re.fullmatch(
                r"\d{4}-\d\d-\d\d"
                if logical == "date"
                else r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d{1,6})?",
                v,
            )
            for v in present
        ):
            sql_type = "DATE" if logical == "date" else "TIMESTAMP"
        else:
            warnings.add("Non-ISO dates, offsets or excess precision kept as text.")
    elif logical == "boolean" or tags - {"str"}:
        warnings.add("Stored values projected as text.")
    return sql_type, sorted(warnings)


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def load_table(db, table, run):
    lines = iter(table.pop("data").split("\n"))
    next(lines)
    columns = table["columns"]
    arrays = [[] for _ in columns]
    for line in lines:
        if line:
            for a, v in zip(arrays, json.loads(line)[1], strict=True):
                a.append(v)
    seen = set()
    expressions = []
    for c, a in zip(columns, arrays, strict=True):
        name = c["name"]
        while name.lower() in seen:
            name += "_2"
        seen.add(name.lower())
        typ, notes = convert(c, a)
        if name != c["name"]:
            notes.append("Case collision. SQL alias assigned.")
        c.update(name=name, sql_type=typ, warnings=notes)
        c.pop("missing_policy", None)
        c.pop("type_evidence", None)
        expressions.append(f"unnest(?::VARCHAR[])::{typ} AS {quote(name)}")
    if run:
        db.execute(
            "CREATE TABLE "
            + quote(table["table"])
            + " AS SELECT "
            + ",".join(expressions),
            arrays,
        )


def execute(payload):
    import duckdb

    sql = payload["sql"]
    tables = payload["tables"]
    with duckdb.connect(
        ":memory:",
        config={
            "threads": 1,
            "memory_limit": "96MB",
            "max_temp_directory_size": "0B",
            "enable_external_access": False,
            "allow_community_extensions": False,
            "allow_unsigned_extensions": False,
            "autoload_known_extensions": False,
            "autoinstall_known_extensions": False,
            "python_enable_replacements": False,
        },
    ) as db:
        db.execute("SET enable_progress_bar=false")
        db.execute("SET max_expression_depth=128")
        db.execute("SET lock_configuration=true")
        if sql:
            inspect_sql(db, sql, {t["table"] for t in tables})
        for table in tables:
            load_table(db, table, bool(sql))
        if not sql:
            return {"tables": tables}
        cursor = db.execute(sql)
        names = [d[0] for d in cursor.description]
        size = len(json.dumps(names).encode())
        if len(names) > 64 or size > 16384:
            raise Rejected(
                "Select fewer columns or shorter aliases (maximum 64 columns)."
            )
        rows = []
        truncated = False
        while (row := cursor.fetchone()) is not None:
            cells = [None if v is None else str(v) for v in row]
            size += len(json.dumps(cells).encode()) + 2
            if len(rows) >= ROWS or size > RESULT_BYTES:
                truncated = True
                break
            rows.append(cells)
        return {"columns": names, "rows": rows, "truncated": truncated}


if __name__ == "__main__":
    try:
        restrict_process()
        # Trusted server-supplied wheel path. Skip site startup and .pth execution.
        sys.path.append(sys.argv[1])
        result = execute(json.load(sys.stdin.buffer))
    except Rejected as exc:
        result = {"error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - never expose database errors or query text
        result = {
            "error": type(exc).__name__
            + ": check SQL syntax, column types and resource limits."
        }
    print(json.dumps(result))
