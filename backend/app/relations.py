"""Plan joins from key frequencies, then stream approved results into V01."""

from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.exploration.values import exact_key, missing, nonfinite
from app.ingestion.validation import ImportErrorResponse
from app.storage.snapshots import (
    SnapshotColumn,
    SnapshotRow,
    encode_cell,
    json_line,
    new_id,
)


class Relation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    left: str
    left_version: str
    right: str
    right_version: str
    kind: Literal["inner", "left", "right", "full", "append"]
    pairs: list[list[int]] = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    apply: bool = False


def absent(value, column):
    return (
        missing(value)
        or nonfinite(value)
        or (column.missing_policy and column.missing_policy.matches(value))
    )


def index_rows(snapshot, schema, positions):
    groups = defaultdict(list)
    types = [set() for _ in positions]
    for row in snapshot.rows:
        key = []
        for i, pos in enumerate(positions):
            value = row.values[pos]
            if not absent(value, schema[pos]):
                types[i].add(type(value).__name__)
                key.append(exact_key(value))
        groups[tuple(key) if len(key) == len(positions) else None].append(row)
    return groups, types


def stats(groups, other):
    missing_count = len(groups.get(None, ()))
    matched = sum(
        len(rows) for k, rows in groups.items() if k is not None and k in other
    )
    duplicates = sum(len(rows) - 1 for k, rows in groups.items() if k is not None)
    return {
        "unique": not duplicates,
        "duplicates": duplicates,
        "missing": missing_count,
        "matched": matched,
        "unmatched": sum(map(len, groups.values())) - matched,
    }


def output_schema(left, right):
    result = list(left)
    used = {c.name for c in left}
    for column in right:
        name = column.name
        i = 1
        while name in used:
            i += 1
            name = f"{column.name[:110]}_right_{i}"
        result.append(column.model_copy(update={"name": name}))
        used.add(name)
    return result


def plan(spec, snapshots, schemas, limits, budget):
    append = spec.kind == "append"
    sides = []
    for side, (snap, schema) in enumerate(zip(snapshots, schemas, strict=True)):
        positions = [pair[side] for pair in spec.pairs if len(pair) == 2]
        if (
            len(set(positions)) != len(spec.pairs)
            or any(i < 0 or i >= len(schema) for i in positions)
            or (append and len(positions) != len(schema))
        ):
            raise ImportErrorResponse(
                422,
                "MAPPING",
                "Map distinct columns. Append requires every column on each side once.",
            )
        sides.append(index_rows(snap, schema, positions))
    (a, at), (b, bt) = sides
    left, right = schemas
    issues = []
    compatibility = []
    for (i, j), x, y in zip(spec.pairs, at, bt, strict=True):
        ok = not x or not y or (x == y if append else bool(x & y))
        if append:
            ok = (
                ok
                and left[i].logical_type == right[j].logical_type
                and left[i].missing_policy == right[j].missing_policy
            )
        compatibility.append(
            f"{left[i].name} ({', '.join(sorted(x)) or 'empty'}) / {right[j].name} ({', '.join(sorted(y)) or 'empty'})"
        )
        if not ok:
            issues.append("Incompatible columns: " + compatibility[-1])
    ls, rs = stats(a, b), stats(b, a)
    schema = left if append else output_schema(left, right)
    schema = [c.model_copy(update={"type_evidence": None}) for c in schema]
    columns = tuple(SnapshotColumn(new_id(), c.name) for c in schema)
    matches = sum(
        len(rows) * len(b.get(k, ())) for k, rows in a.items() if k is not None
    )
    keep_a = spec.kind in ("left", "full")
    keep_b = spec.kind in ("right", "full")
    rows = (
        sum(len(s.rows) for s in snapshots)
        if append
        else matches + keep_a * ls["unmatched"] + keep_b * rs["unmatched"]
    )
    many = any(
        k is not None and len(v) > 1 and len(b.get(k, ())) > 1 for k, v in a.items()
    )
    if (
        rows > limits.rows
        or len(schema) > limits.columns
        or rows * len(schema) > limits.cells
    ):
        issues.append("Result exceeds row, column or cell limits.")
    # Each encoded row has 40 fixed bytes plus one comma per cell except the first.
    size = len(
        json_line(
            {"format": "refyn-jsonl-1", "columns": [[c.id, c.name] for c in columns]}
        )
    ) + rows * (39 + len(schema))
    for groups, other, keep, width in (
        (a, b, keep_a, len(right)),
        (b, a, keep_b, len(left)),
    ):
        for key, group in groups.items():
            copies = 1 if append else len(other.get(key, ())) if key is not None else 0
            if not copies and keep:
                copies = 1
                size += 4 * width * len(group)
            if copies:
                size += copies * sum(
                    len(json_line([encode_cell(v) for v in row.values]))
                    - 2
                    - len(row.values)
                    for row in group
                )
    if size > min(budget, limits.snapshot):
        issues.append("Result exceeds available snapshot or workspace storage.")
    report = {
        "rows": rows,
        "columns": len(columns),
        "bytes": size,
        "issues": issues,
        "compatibility": compatibility,
    }
    if not append:
        report.update(
            left=ls,
            right=rs,
            cardinality=("one" if ls["unique"] else "many")
            + " to "
            + ("one" if rs["unique"] else "many"),
            expansion=many,
        )

    def records():
        if append:
            order = [j for i, j in sorted(spec.pairs)]
            for row in snapshots[0].rows:
                yield SnapshotRow(new_id(), row.values)
            for row in snapshots[1].rows:
                yield SnapshotRow(new_id(), tuple(row.values[j] for j in order))
            return
        for key, group in a.items():
            targets = b.get(key) if key is not None else None
            for row in group:
                if targets:
                    for target in targets:
                        yield SnapshotRow(new_id(), row.values + target.values)
                elif keep_a:
                    yield SnapshotRow(new_id(), row.values + (None,) * len(right))
        if keep_b:
            for key, group in b.items():
                if key is None or key not in a:
                    for row in group:
                        yield SnapshotRow(new_id(), (None,) * len(left) + row.values)

    return report, schema, columns, records()
