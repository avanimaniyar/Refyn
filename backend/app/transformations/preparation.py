"""Common generation of stable output columns and group imputations."""

from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
from typing import Literal

from pydantic import Field, PrivateAttr

from app.exploration.schemas import ExplorerColumn, Identity
from app.exploration.values import NUMERICAL, binary64, display, exact_key, missing
from app.ingestion.validation import check_cell, names_for
from app.storage.snapshots import Snapshot, SnapshotColumn, SnapshotRow

from .cleaning.common import (
    ColumnScope,
    indexes,
    invalid,
    output,
    register,
    scoped,
    update_cells,
)
from .cleaning.missing import computed
from .registry import Execution, column_position
from .schemas import ChangeExample, OperationTarget


class Preparation(ColumnScope):
    _version: str = PrivateAttr(default="")
    _limits = PrivateAttr(default=None)


def gap(value, column):
    return missing(value) or bool(
        column.missing_policy and column.missing_policy.matches(value)
    )


def extend(params, base, columns, names, kinds, values, summary, warnings):
    params._limits.shape(len(base.rows), len(columns) + len(names))
    names_for([c.name for c in columns] + names)
    added = [
        ExplorerColumn(
            id=sha256(
                f"{params._version}/{params.column_id}/{name}".encode()
            ).hexdigest()[:32],
            name=name,
            logical_type=kind,
            storage_dtype="object",
            type_source="confirmed",
        )
        for name, kind in zip(names, kinds, strict=True)
    ]
    rows = []
    examples = []
    size = 0
    for pos, (row, items) in enumerate(zip(base.rows, values, strict=True), 1):
        for col, value in zip(added, items, strict=True):
            check_cell(value)
            size += len(str(value).encode()) if value is not None else 1
            if size > 16 * 1024**2:
                raise invalid("Generated values exceed the 16 MiB feature budget.")
            if len(examples) < 8:
                examples.append(
                    ChangeExample(
                        kind="cell",
                        column_id=col.id,
                        row_id=row.id,
                        position=pos,
                        after=display(value),
                        reason="New column " + col.name,
                    )
                )
        rows.append(SnapshotRow(row.id, row.values + tuple(items)))
    snap = Snapshot(
        base.columns + tuple(SnapshotColumn(c.id, c.name) for c in added), tuple(rows)
    )
    targets = [
        OperationTarget(
            column_id=c.id,
            before_name=None,
            after_name=c.name,
            logical_type=c.logical_type,
        )
        for c in added
    ]
    return Execution(
        snap, columns + added, targets, tuple(warnings), summary, tuple(examples)
    )


class Group(Preparation):
    groups: list[Identity] = Field(min_length=1, max_length=5)
    method: Literal["mean", "median", "mode"]
    minimum: int = Field(ge=1, le=100000)
    fallback: Literal["leave", "global", "reject"]
    missing_keys: Literal["leave", "include", "fallback"]
    indicator: str | None = Field(default=None, min_length=1, max_length=128)
    allow_rounding: bool = False


def group_fill(p, base, columns):
    i = column_position(columns, p.column_id)
    keys = indexes(columns, p.groups)
    policy_numeric = columns[i].missing_policy and columns[i].logical_type in {
        "text",
        "mixed",
        "uncertain",
        "categorical",
    }
    if i in keys or (
        p.method != "mode"
        and columns[i].logical_type not in NUMERICAL
        and not policy_numeric
    ):
        raise invalid(
            "Use separate grouping columns and a numerical target for mean or median."
        )
    buckets = defaultdict(list)
    valid = []
    pending = {}
    seen = set()
    for row in base.rows:
        parts = tuple(
            None if gap(row.values[j], columns[j]) else exact_key(row.values[j])
            for j in keys
        )
        key = None if None in parts and p.missing_keys != "include" else parts
        if key is not None:
            seen.add(key)
            if len(seen) > 10000:
                raise invalid(
                    "Reduce grouping cardinality to at most 10,000 combined groups."
                )
        value = row.values[i]
        if gap(value, columns[i]):
            pending[row.id] = key
        elif p.method == "mode" or binary64(value) is not None:
            valid.append(row)
            if key is not None:
                buckets[key].append(row)
        else:
            raise invalid(
                "Every present target must be numerical. Check the missingness policy or convert the column first."
            )
    warnings = [
        "Grouping may reduce variance. Verify group comparability and avoid target or future information leakage.",
        "Policy matches and physical gaps are fill targets. Tied modes use the selected fallback.",
    ]

    def statistic(rows):
        if len(rows) < p.minimum:
            return None
        if p.method == "mode":
            counts = Counter(exact_key(r.values[i]) for r in rows)
            best = counts.most_common(2)
            if len(best) > 1 and best[0][1] == best[1][1]:
                return None
            return next(
                r.values[i] for r in rows if exact_key(r.values[i]) == best[0][0]
            )
        value, notes = computed(p, rows, i)
        if notes and notes[0] not in warnings:
            warnings.extend(notes)
        return value

    fitted = {
        key: statistic(buckets[key]) for key in set(pending.values()) if key is not None
    }
    counts = Counter()
    global_value = []

    def change(row, value):
        if row.id not in pending:
            return value
        key = pending[row.id]
        if key is None and p.missing_keys == "leave":
            counts["Skipped missing keys"] += 1
            return value
        replacement = fitted.get(key)
        if replacement is None:
            counts["Fallback rows"] += 1
            if p.fallback == "reject":
                raise invalid(
                    "A group is insufficient, has a tied mode or lacks a usable key."
                )
            if p.fallback == "leave":
                return value
            if not global_value:
                global_value.append(statistic(valid))
            replacement = global_value[0]
            if replacement is None:
                raise invalid("Global fallback has insufficient values or a tied mode.")
        if gap(replacement, columns[i]):
            raise invalid(
                "A replacement would still be excluded by the missingness policy."
            )
        return replacement

    rows, changed = update_cells(base, i, change)
    result = output(
        base,
        columns,
        rows,
        [i],
        {
            "Observed groups": len(seen),
            "Groups needing treatment": len(fitted),
            "Eligible groups": sum(v is not None for v in fitted.values()),
            "Fallback rows": counts["Fallback rows"],
            "Skipped missing keys": counts["Skipped missing keys"],
            "Filled": changed,
            "Remaining gaps": len(pending) - changed,
        },
        tuple(warnings),
        update=[i],
    )
    if not p.indicator:
        return result
    extra = extend(
        p,
        result.snapshot,
        result.columns,
        [p.indicator],
        ["boolean"],
        ((row.id in pending,) for row in rows),
        result.summary,
        warnings,
    )
    return replace(
        extra, targets=result.targets + extra.targets, examples=extra.examples[:2]
    )


GROUP = register(
    "group_impute",
    "Fill by group",
    "Missing values",
    "Use within-group statistics and an explicit fallback.",
    Group,
    scoped,
    group_fill,
    effects=("columns", "values", "types"),
)
