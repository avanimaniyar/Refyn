from app.exploration.schemas import ColumnProfile
from app.quality.schemas import Outlier
from app.statistics_core import percent

from .schemas import CATEGORY_TYPES, MAX_INSIGHTS, Correlation, Insight

MIN_DOMINANCE = 10
MIN_RELATIONSHIP = 20


def observations(
    profiles: list[ColumnProfile],
    outliers: list[Outlier],
    relationships: list[tuple[ColumnProfile, ColumnProfile, Correlation]],
) -> tuple[list[Insight], int]:
    items: list[Insight] = []
    iqr = {metric.column_id: metric for metric in outliers if metric.method == "iqr"}

    for profile in profiles:
        column = profile.column
        columns = [column]
        total = column.missing + column.non_missing
        stats = profile.numeric or profile.temporal
        invalid = stats.invalid if stats else 0
        if column.missing or invalid:
            items.append(
                Insight(
                    rule="analytical_coverage",
                    columns=columns,
                    observation="Some rows are unavailable for this column's analysis.",
                    evidence={
                        "Total rows": total,
                        "Missing": column.missing,
                        "Incompatible": invalid,
                    },
                    limitation="Analytical statistics use eligible observations. Missing-like text remains stored text.",
                )
            )
        if (
            column.logical_type in CATEGORY_TYPES
            and column.non_missing >= MIN_DOMINANCE
            and profile.top_values
        ):
            top = profile.top_values[0]
            if top.percent >= 60:
                items.append(
                    Insight(
                        rule="dominant_category",
                        columns=columns,
                        observation="One category accounts for at least 60% of present values.",
                        evidence={
                            "Category": top.value.text or top.value.kind,
                            "Count": top.count,
                            "Present": column.non_missing,
                            "Share (%)": top.percent,
                        },
                        limitation="Uses exact stored categories and excludes null and absent fields.",
                    )
                )
        numeric = profile.numeric
        if numeric is None or numeric.valid == 0:
            continue
        if numeric.valid >= 2 and numeric.minimum == numeric.maximum:
            items.append(
                Insight(
                    rule="constant_numeric",
                    columns=columns,
                    observation="Eligible values are constant.",
                    evidence={
                        "Value": numeric.minimum,
                        "Valid observations": numeric.valid,
                    },
                    limitation="A constant variable has no defined Pearson correlation.",
                )
            )
        metric = iqr.get(column.id)
        if metric and metric.applicable and metric.flagged:
            items.append(
                Insight(
                    rule="iqr_extremes",
                    columns=columns,
                    observation="The IQR rule flagged potential statistical extremes.",
                    evidence={
                        "Flagged": metric.flagged,
                        "Valid observations": metric.observations,
                        "Share (%)": percent(metric.flagged, metric.observations),
                    },
                    limitation="Uses 1.5 × IQR fences with at least four valid values and positive IQR. Extremes can be legitimate.",
                )
            )
        if (
            numeric.valid >= MIN_RELATIONSHIP
            and numeric.iqr
            and numeric.median is not None
        ):
            # Quartile skewness uses distances within the finite IQR.
            coefficient = (
                (numeric.q3 - numeric.median) - (numeric.median - numeric.q1)
            ) / numeric.iqr
            if abs(coefficient) >= 0.3:
                direction = "upper" if coefficient > 0 else "lower"
                items.append(
                    Insight(
                        rule="quartile_asymmetry",
                        columns=columns,
                        observation=f"The {direction} half of the middle 50% spans a wider range.",
                        evidence={
                            "Quartile skewness": coefficient,
                            "Valid observations": numeric.valid,
                        },
                        limitation="Bowley quartile skewness describes the middle half at |value| ≥ 0.30. It does not characterize the tails.",
                    )
                )
        if numeric.valid < MIN_RELATIONSHIP:
            items.append(
                Insight(
                    rule="small_sample",
                    columns=columns,
                    observation="This numerical summary has fewer than 20 eligible observations.",
                    evidence={"Valid observations": numeric.valid, "Total rows": total},
                    limitation="Estimates can be unstable with few observations. Review the coverage before comparing results.",
                )
            )
    for left, right, correlation in relationships:
        coefficient = correlation.coefficient
        if (
            correlation.pairs >= MIN_RELATIONSHIP
            and coefficient is not None
            and abs(coefficient) >= 0.7
        ):
            direction = "positive" if coefficient > 0 else "negative"
            items.append(
                Insight(
                    rule="strong_pearson",
                    columns=[left.column, right.column],
                    observation=(
                        "These measurements may carry redundant linear information."
                        if abs(coefficient) >= 0.95
                        else f"These variables have a strong {direction} linear association."
                    ),
                    evidence={
                        "Pearson r": coefficient,
                        "Complete pairs": correlation.pairs,
                    },
                    limitation="This rule uses |r| ≥ 0.70 and at least 20 complete pairs. Association alone does not establish causation.",
                )
            )
        elif 0 < correlation.pairs < MIN_RELATIONSHIP:
            items.append(
                Insight(
                    rule="small_pair_sample",
                    columns=[left.column, right.column],
                    observation="This pair has fewer than 20 complete observations.",
                    evidence={"Complete pairs": correlation.pairs},
                    limitation="A few observations can strongly influence the estimated relationship.",
                )
            )
    return items[:MAX_INSIGHTS], max(0, len(items) - MAX_INSIGHTS)
