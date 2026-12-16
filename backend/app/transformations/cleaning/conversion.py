import re
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from app.exploration.values import display, exact_key, missing, number_value, text_value
from app.value_parsing import (
    LEADING_ZERO,
    DateFormat,
    NumericLocale,
    parse_boolean,
    parse_date_text,
    parse_datetime_text,
    parse_number_text,
)

from ..comparison import EXAMPLES
from ..registry import column_position
from ..schemas import ChangeExample
from .common import ColumnScope, invalid, output, register, scoped, update_cells


class Convert(ColumnScope):
    target: Literal["integer", "decimal", "text", "boolean", "date", "datetime"]
    failures: Literal["reject", "preserve", "null"] = "reject"
    allow_identifier_loss: bool = False
    boolean_tokens: Literal["true_false", "extended", "extended_v2"] = "true_false"
    numeric_locale: NumericLocale | None = None
    currency: Literal["$", "€", "£", "¥", "₹"] | None = None
    percent: Literal["reject", "fraction", "points"] = "reject"
    accounting: bool = False


class Dates(ColumnScope):
    method: Literal["parse_date", "parse_datetime", "format_text"]
    format: DateFormat
    failures: Literal["reject", "preserve", "null"] = "reject"
    allow_time_loss: bool = False
    flexible_date: bool = False


class ConversionFailure(ValueError):
    """A conversion failure with a display-safe explanation."""


def incompatible(reason: str) -> ConversionFailure:
    return ConversionFailure(reason)


def parse_date(value, pattern, *, flexible=False):
    if not isinstance(value, str):
        raise incompatible("Date parsing requires stored text or a date.")
    if flexible:
        return parse_date_text(value, pattern)
    if pattern == "iso":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise incompatible(
                "Expected YYYY-MM-DD. Use Parse or format dates to specify a different source format."
            )
        return date.fromisoformat(value)
    if not re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", value):
        raise incompatible(
            "The value does not match the selected day/month/year or month/day/year format."
        )
    first, second, year = map(int, value.split("/"))
    month, day = (second, first) if pattern == "dmy" else (first, second)
    return date(year, month, day)


def parse_datetime(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?",
        value,
    ):
        raise incompatible(
            "Expected an ISO timestamp with up to six fractional second digits and an optional UTC offset."
        )
    return parse_datetime_text(value)


def convert_value(value, params):
    match params.target:
        case "text":
            return text_value(value)
        case "integer" | "decimal":
            if (
                isinstance(value, str)
                and LEADING_ZERO.fullmatch(value.strip())
                and not params.allow_identifier_loss
            ):
                raise incompatible(
                    "This text has leading zeros. Keep it as text if those zeros carry meaning."
                )
            number = (
                Decimal.from_float(value)
                if type(value) is float
                else parse_number_text(
                    value,
                    params.numeric_locale or "plain",
                    currency=params.currency,
                    percent=params.percent,
                    accounting=params.accounting,
                )
                if isinstance(value, str)
                else number_value(value)
            )
            if (
                number is None
                or not number.is_finite()
                or abs(number.adjusted()) >= 4000
                or abs(number.as_tuple().exponent) > 4096
            ):
                raise incompatible(
                    "The value is not a finite number in the supported range."
                )
            if (
                isinstance(value, str)
                and params.numeric_locale is None
                and "." in value
            ):
                grouped = parse_number_text(
                    value,
                    "de_DE",
                    currency=params.currency,
                    percent=params.percent,
                    accounting=params.accounting,
                )
                if grouped is not None and grouped != number:
                    raise incompatible(
                        "Confirm the numeric locale for ambiguous separators."
                    )
            if params.target == "decimal":
                return number
            if number != number.to_integral_value():
                raise incompatible(
                    "This value has a fractional part. Choose Decimal to keep it."
                )
            return int(number)
        case "boolean":
            if isinstance(value, bool):
                return value
            if not isinstance(value, str):
                raise incompatible(
                    "This value is neither a stored boolean nor a supported text token."
                )
            if params.boolean_tokens == "extended_v2":
                parsed = parse_boolean(value, extended=True)
                if parsed is not None:
                    return parsed
            labels = {"true": True, "false": False}
            if params.boolean_tokens == "extended":
                labels.update({"yes": True, "no": False, "1": True, "0": False})
            if value.strip().casefold() in labels:
                return labels[value.strip().casefold()]
            raise incompatible("The value does not match the selected boolean tokens.")
        case "date":
            if isinstance(value, datetime):
                raise incompatible(
                    "This timestamp contains time information. Use Parse or format dates to review date-only output explicitly."
                )
            return value if type(value) is date else parse_date(value, "iso")
        case "datetime":
            return value if isinstance(value, datetime) else parse_datetime(value)
    raise ValueError


def date_value(value, params):
    if params.method == "parse_datetime":
        return value if isinstance(value, datetime) else parse_datetime(value)
    if params.method == "parse_date":
        if isinstance(value, datetime):
            if params.allow_time_loss:
                return value.date()
            raise incompatible(
                "Date-only output would discard the stored time and any offset."
            )
        return (
            value
            if type(value) is date
            else parse_date(value, params.format, flexible=params.flexible_date)
        )
    if not isinstance(value, date):
        raise incompatible(
            "Formatting requires a stored date or datetime. Parse text first."
        )
    if params.format == "iso":
        return value.isoformat()
    if isinstance(value, datetime) and not params.allow_time_loss:
        raise incompatible(
            "This format would discard the stored time and any offset. ISO text preserves them."
        )
    return value.strftime("%d/%m/%Y" if params.format == "dmy" else "%m/%d/%Y")


def conversion_result(params, base, columns, target, convert, warnings):
    i = column_position(columns, params.column_id)
    converted = failed = unchanged = 0
    failures = []
    positions = {row.id: index for index, row in enumerate(base.rows, 1)}

    def change(row, value):
        nonlocal converted, failed, unchanged
        if missing(value):
            unchanged += 1
            return value
        try:
            candidate = convert(value, params)
        except (TypeError, ValueError, InvalidOperation, OverflowError) as exc:
            failed += 1
            if len(failures) < EXAMPLES:
                failures.append(
                    ChangeExample(
                        kind="conversion_failure",
                        row_id=row.id,
                        position=positions[row.id],
                        column_id=columns[i].id,
                        before=display(value),
                        after=display(None if params.failures == "null" else value),
                        reason=str(exc)
                        if isinstance(exc, ConversionFailure)
                        else "The value falls outside the selected format or supported range.",
                    )
                )
            return None if params.failures == "null" else value
        if exact_key(candidate) == exact_key(value):
            unchanged += 1
        else:
            converted += 1
        return candidate

    rows, _ = update_cells(base, i, change)
    if failed and params.failures == "reject":
        blocked = output(
            base,
            columns,
            base.rows,
            [i],
            {
                "Convertible values": converted,
                "Failed conversions": failed,
                "Unchanged values": unchanged,
                "Resulting logical type": columns[i].logical_type,
            },
            (
                "Conversion rejected. Review the incompatible examples or choose an explicit failure policy.",
            ),
        )
        return replace(blocked, examples=tuple(failures))
    result_type = (
        "mixed"
        if failed
        and params.failures == "preserve"
        and (converted or unchanged > sum(missing(row.values[i]) for row in base.rows))
        else target
    )
    if failed and params.failures == "preserve" and converted == 0:
        result_type = columns[i].logical_type
    if not any(not missing(row.values[i]) for row in rows):
        result_type = "uncertain"
    metadata = columns.copy()
    metadata[i] = metadata[i].model_copy(
        update={
            "logical_type": result_type,
            "type_source": "confirmed",
            "type_evidence": None,
        }
    )
    result = output(
        base,
        metadata,
        rows,
        [i],
        {
            "Converted values": converted,
            "Failed conversions": failed,
            "Unchanged values": unchanged,
            "Failures replaced with null": failed if params.failures == "null" else 0,
            "Resulting logical type": result_type,
        },
        warnings,
    )
    return replace(result, examples=tuple(failures))


def convert(params, base, columns):
    return conversion_result(
        params,
        base,
        columns,
        params.target,
        convert_value,
        (
            "Conversion can change stored representations. Nulls and absent fields are preserved.",
            "Leading zeros are preserved unless loss is explicitly allowed.",
        ),
    )


def dates(params, base, columns):
    if params.method == "parse_datetime" and params.format != "iso":
        raise invalid("Datetime parsing accepts only ISO timestamps.")
    target = {
        "parse_date": "date",
        "parse_datetime": "datetime",
        "format_text": "text",
    }[params.method]
    return conversion_result(
        params,
        base,
        columns,
        target,
        date_value,
        (
            "ISO datetime offsets are preserved. Date-only output drops the time and offset only if explicitly allowed.",
        ),
    )


OPERATIONS = (
    register(
        "convert_type",
        "Convert data type",
        "Data types",
        "Convert stored values using explicit failure policies.",
        Convert,
        scoped,
        convert,
    ),
    register(
        "parse_format_date",
        "Parse or format dates",
        "Dates",
        "Parse text using an explicit format or format stored dates as text.",
        Dates,
        scoped,
        dates,
    ),
)
