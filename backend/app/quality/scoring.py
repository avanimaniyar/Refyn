from app.exploration.schemas import DatasetProfile
from app.statistics_core import percent

from .schemas import Dimension, RuleMetric

METHODOLOGY = "refyn-quality-v1"
EXPLANATION = "The score reflects structural checks and documented rules. Even a high score cannot establish factual accuracy."
UNAVAILABLE_REASONS = {
    "completeness": "There are no data cells to check.",
    "uniqueness": "There are no rows with data columns to compare.",
    "consistency": "There are no eligible categorical labels to check.",
    "validity": "There are no native numerical values in confidently numerical columns. Numeric text has no independent validation rule.",
}


def score_quality(
    summary: DatasetProfile, checked: int, inconsistent: int, native: int, invalid: int
) -> tuple[float | None, list[Dimension]]:
    specs = (
        (
            "completeness",
            30,
            summary.non_missing_cells,
            summary.total_cells,
            "present_cells",
            "Counts explicit nulls, absent fields, and text selected by analytical policies as missing.",
            ["Policy-selected values remain stored as text."],
        ),
        (
            "uniqueness",
            25,
            summary.rows - summary.duplicate_excess if summary.columns else 0,
            summary.rows if summary.columns else 0,
            "exact_duplicate_excess",
            "Each exact stored row contributes once. Additional copies lower the score.",
            ["Repeated individual column values and inferred primary keys."],
        ),
        (
            "consistency",
            25,
            checked - inconsistent,
            checked,
            "categorical_whitespace",
            "One check per non-placeholder categorical label. Outer whitespace or repeated internal whitespace fails the check once.",
            [
                "Case and category variants, free-text formatting, mixed types and placeholder labels."
            ],
        ),
        (
            "validity",
            20,
            native - invalid,
            native,
            "native_numeric_finite",
            "Checks whether native numerical values in logically numerical columns are finite.",
            [
                "Inferred syntax claims, ambiguous dates, mixed and uncertain types, and unconfigured domain rules."
            ],
        ),
    )
    total = sum(weight for _, weight, _, opportunities, *_ in specs if opportunities)
    dimensions = [
        Dimension(
            key=key,
            score=percent(passing, opportunities),
            applicable=bool(opportunities),
            unavailable_reason=None if opportunities else UNAVAILABLE_REASONS[key],
            weight=weight,
            effective_weight=(100 * weight / total if opportunities else 0),
            numerator=passing,
            denominator=opportunities,
            rules=[
                RuleMetric(
                    id=rule,
                    description=explanation,
                    numerator=passing,
                    denominator=opportunities,
                )
            ],
            excluded_checks=excluded,
            explanation=explanation,
        )
        for key, weight, passing, opportunities, rule, explanation, excluded in specs
    ]
    overall = (
        sum((dimension.score or 0) * dimension.weight for dimension in dimensions)
        / total
        if total
        else None
    )
    return overall, dimensions
