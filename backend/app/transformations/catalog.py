from .cleaning import conversion, missing, policy, rows, text
from .registry import OPERATIONS
from .structural import columns
from .structural import rows as structural_rows

for operation in (
    *missing.OPERATIONS,
    policy.OPERATION,
    *rows.OPERATIONS,
    *text.OPERATIONS,
    *conversion.OPERATIONS,
    *columns.OPERATIONS,
    *structural_rows.OPERATIONS,
):
    OPERATIONS[operation.info.id] = operation
