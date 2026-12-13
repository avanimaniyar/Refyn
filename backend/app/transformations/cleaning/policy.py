from app.exploration.schemas import ExplorerColumn
from app.ingestion.schemas import MissingPolicy
from app.storage.snapshots import Snapshot

from ..registry import column_position
from .common import ColumnScope, output, register, scoped


class PolicyParameters(ColumnScope):
    policy: MissingPolicy


def set_policy(params: PolicyParameters, base: Snapshot, columns: list[ExplorerColumn]):
    index = column_position(columns, params.column_id)
    policy = params.policy
    matched = sum(policy.matches(row.values[index]) for row in base.rows)
    metadata = columns.copy()
    metadata[index] = metadata[index].model_copy(
        update={
            "missing_policy": policy
            if policy.empty or policy.whitespace or policy.tokens
            else None,
        }
    )
    return output(
        base,
        metadata,
        base.rows,
        [index],
        {
            "Text observations excluded from analysis": matched,
            "Storage metadata changes": int(metadata[index] != columns[index]),
        },
        ("Stored cells stay intact. This policy changes analytical coverage.",),
    )


OPERATION = register(
    "set_missing_policy",
    "Set analytical missingness",
    "Missing values",
    "Define which stored text should count as missing in analysis.",
    PolicyParameters,
    scoped,
    set_policy,
    effects=(),
)
