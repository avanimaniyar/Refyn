from .cleaning import conversion, missing, rows, text
from .registry import OPERATIONS

for operation in (
    *missing.OPERATIONS,
    *rows.OPERATIONS,
    *text.OPERATIONS,
    *conversion.OPERATIONS,
):
    OPERATIONS[operation.info.id] = operation
