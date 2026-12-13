from .cleaning import conversion, missing, policy, rows, text
from .features import FEATURE
from .preparation import GROUP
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
    GROUP,
    FEATURE,
):
    OPERATIONS[operation.info.id] = operation
