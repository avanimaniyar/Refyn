from collections import Counter
from itertools import islice

from app.exploration.service import DatasetReads, schema
from app.exploration.values import NUMERICAL, display, exact_key, missing

from .cleaning.common import invalid
from .cleaning.rows import assessment
from .registry import column_position
from .schemas import Inspection, InspectionValue
from .selectors import portable_value

PAGE_SIZE = 25


def inspect_values(
    reads: DatasetReads,
    token: str | None,
    dataset_id: str,
    version_id: str,
    column_id: str,
    kind: str,
    page: int,
) -> Inspection:
    reads.store.active_metadata(token, dataset_id, version_id)
    with reads.expensive(profile=True):
        dataset, base, _ = reads.store.read_active(token, dataset_id, version_id)
        columns = schema(dataset, base)
        i = column_position(columns, column_id)
        note = None
        if kind in {"iqr", "zscore"}:
            if columns[i].logical_type not in NUMERICAL:
                raise invalid("Choose a numerical column.")
            result = assessment(base, i, columns[i], kind)
            flagged = {row.id for row in result.rows}
            data = [
                (row, position, 1)
                for position, row in enumerate(base.rows, 1)
                if row.id in flagged
            ]
            note = result.metric.reason
        else:
            counts = Counter()
            representatives = {}
            for position, row in enumerate(base.rows, 1):
                value = row.values[i]
                if missing(value) or (
                    kind == "categories" and not isinstance(value, str)
                ):
                    continue
                key = exact_key(value)
                counts[key] += 1
                representatives.setdefault(key, (row, position))
            peak = max(counts.values(), default=0)
            data = [
                (row, position, counts[key])
                for key, (row, position) in representatives.items()
                if kind != "mode" or counts[key] == peak
            ]
        start = (page - 1) * PAGE_SIZE
        values = [
            InspectionValue(
                row_id=row.id,
                position=position,
                count=count,
                value=display(row.values[i]),
                selector=portable_value(row.values[i]) if kind == "mode" else None,
                source_text=row.values[i]
                if kind == "categories" and len(row.values[i]) <= 4096
                else None,
            )
            for row, position, count in islice(data, start, start + PAGE_SIZE)
        ]
        reads.store.active_metadata(token, dataset_id, version_id)
        return Inspection(
            dataset_id=dataset_id,
            version_id=version_id,
            column_id=column_id,
            kind=kind,
            total=len(data),
            page=page,
            values=values,
            note=note,
        )
