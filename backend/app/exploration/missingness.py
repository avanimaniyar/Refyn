from collections.abc import Sequence
from dataclasses import replace

from app.ingestion.schemas import Column
from app.storage.snapshots import Snapshot


def analytical_snapshot(snapshot: Snapshot, columns: Sequence[Column]) -> Snapshot:
    """Mask selected text for chart calculations while retaining stored data."""
    policies = [
        (index, policy)
        for index, column in enumerate(columns)
        if (policy := column.missing_policy) is not None
    ]
    if not policies:
        return snapshot
    rows = []
    for row in snapshot.rows:
        indexes = [i for i, policy in policies if policy.matches(row.values[i])]
        if indexes:
            values = list(row.values)
            for index in indexes:
                values[index] = None
            row = replace(row, values=tuple(values))
        rows.append(row)
    return replace(snapshot, rows=tuple(rows))
