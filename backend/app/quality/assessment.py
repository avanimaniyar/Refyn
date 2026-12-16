from dataclasses import dataclass
from hashlib import sha256
from itertools import islice

import numpy as np

from app.exploration.schemas import DatasetProfile, ExplorerColumn
from app.exploration.values import display
from app.statistics_core import percent
from app.storage.snapshots import Snapshot, SnapshotRow

from .detectors import Candidate, detect_column, duplicates, identifier_name
from .schemas import Assessment, Evidence, EvidenceValue, Issue, Outlier, Recommendation
from .scoring import EXPLANATION, METHODOLOGY, score_quality

EXAMPLE_LIMIT = 10
EVIDENCE_COLUMNS = 8


@dataclass(frozen=True)
class FindingRule:
    category: str
    title: str
    explanation: str
    family: str
    action: str
    risk: str
    scores: bool = False
    informational: bool = False


RULES = {
    "missing": FindingRule(
        "completeness",
        "Missing values",
        "The field is null or absent.",
        "missing_values",
        "Review missing values",
        "Filling a gap can hide why the information is missing.",
        True,
    ),
    "duplicates": FindingRule(
        "uniqueness",
        "Exact duplicate rows",
        "All stored cells match another row. Evidence includes every group member. Only excess rows affect the score.",
        "deduplication",
        "Review duplicate groups",
        "Repeated events may be legitimate. Removing rows loses observations.",
        True,
    ),
    "policy_missing": FindingRule(
        "completeness",
        "Policy-defined missing text",
        "The stored text is excluded by this column's analytical missingness policy.",
        "missingness_policy",
        "Review the analytical missingness policy",
        "A token may be an intentional category.",
        True,
    ),
    "missing_like": FindingRule(
        "completeness",
        "Missing-like text",
        "Empty text, whitespace-only text and recognized placeholder tokens remain stored as text.",
        "missing_values",
        "Confirm placeholder meanings",
        "A token may be an intentional category.",
        informational=True,
    ),
    "categorical_whitespace": FindingRule(
        "consistency",
        "Whitespace in category labels",
        "A label has outer whitespace or repeated internal whitespace.",
        "trim",
        "Review whitespace before standardizing labels",
        "Changes can merge categories or alter intentional spacing.",
        True,
    ),
    "text_whitespace": FindingRule(
        "consistency",
        "Outer whitespace in text",
        "Text has leading or trailing whitespace.",
        "trim",
        "Review whether to trim outer whitespace",
        "Whitespace may have meaning in free text.",
    ),
    "category_variants": FindingRule(
        "consistency",
        "Potential category variants",
        "Distinct labels match after case folding and whitespace normalization.",
        "category_mapping",
        "Review a category mapping or case standardization",
        "Similar labels can represent different categories.",
    ),
    "native_nonfinite": FindingRule(
        "validity",
        "Non-finite native numbers",
        "The stored number is infinite or NaN.",
        "type_review",
        "Review the source of non-finite values",
        "Replacing special values can hide a calculation or source issue.",
        True,
    ),
    "conversion_review": FindingRule(
        "validity",
        "Logical representation needs review",
        "The analytical conversion for this inferred type cannot use this stored value.",
        "type_review",
        "Confirm the intended type and format",
        "Coercion can lose precision, identifiers, offsets or other information.",
    ),
    "ambiguous_date": FindingRule(
        "validity",
        "Ambiguous date text",
        "The text matches a date pattern whose day and month may be interpreted differently.",
        "date_format",
        "Confirm the source date format",
        "Guessing day and month order can change a date.",
    ),
    "datetime_format": FindingRule(
        "consistency",
        "Mixed timestamp separators",
        "Parsed timestamp text uses both a space and T between date and time.",
        "date_format",
        "Review timestamp display formatting",
        "A format change can lose timezone information or precision.",
    ),
    "mixed_type": FindingRule(
        "consistency",
        "Mixed or uncertain representation",
        "The inferred type is mixed or uncertain. Examples show the values in scope for review.",
        "type_review",
        "Review the intended column type",
        "Forcing one type can discard intentional representations.",
    ),
    "iqr": FindingRule(
        "outliers",
        "Potential IQR outliers",
        "Finite analytical values fall strictly outside the 1.5 × IQR fences.",
        "outlier_review",
        "Inspect flagged values in context",
        "Extreme values can represent legitimate events.",
        informational=True,
    ),
    "zscore": FindingRule(
        "outliers",
        "Potential Z-score outliers",
        "Finite analytical values have an absolute population Z-score greater than 3.",
        "outlier_review",
        "Inspect flagged values in context",
        "Extreme values can represent legitimate events.",
        informational=True,
    ),
}


@dataclass(frozen=True)
class Quality:
    assessment: Assessment
    examples: dict[str, list[Evidence]]
    matches: dict[str, bytes]
    recommendations: dict[str, Recommendation]
    outliers: list[Outlier]


def severity(rule: FindingRule, share: float | None) -> str:
    if rule.informational:
        return "informational"
    if rule.scores and share is not None:
        if share >= 20:
            return "high"
        if share >= 5:
            return "medium"
    return "low"


def assess(
    profile: DatasetProfile, snapshot: Snapshot, columns: list[ExplorerColumn]
) -> Quality:
    rows = snapshot.rows
    positions = {row.id: index for index, row in enumerate(rows)}
    issues: list[Issue] = []
    examples: dict[str, list[Evidence]] = {}
    matches: dict[str, bytes] = {}
    recommendations: dict[str, Recommendation] = {}
    outliers: list[Outlier] = []
    placeholders = dict.fromkeys(
        ("empty_strings", "whitespace_only", "placeholder_tokens"), 0
    )

    def record(
        candidate: Candidate, index: int | None = None, finite_count: int = 0
    ) -> str:
        column = columns[index] if index is not None else None
        subtype = candidate.subtype
        rule = RULES[subtype]
        key = f"{profile.version.id}/{column.id if column else 'dataset'}/{subtype}"
        issue_id = sha256(key.encode()).hexdigest()[:32]
        recommendation_id = f"{issue_id}-review"
        affected = (
            profile.duplicate_excess if subtype == "duplicates" else len(candidate.rows)
        )
        share = percent(affected, candidate.opportunities)
        column_ids = [column.id] if column else []
        consequence = (
            1.5
            if subtype
            in {
                "conversion_review",
                "mixed_type",
                "ambiguous_date",
                "category_variants",
                "policy_missing",
            }
            else 1
        )
        risk = (share or 0) * consequence
        priority = (
            "high" if risk >= 20 else "medium" if risk >= 5 else severity(rule, share)
        )
        issues.append(
            Issue(
                id=issue_id,
                category=rule.category,
                subtype=subtype,
                title=rule.title,
                column_ids=column_ids,
                affected=affected,
                applicable=candidate.opportunities,
                percent=share,
                severity=severity(rule, share),
                priority=priority,
                rule=subtype,
                explanation=rule.explanation,
                scores=rule.scores,
                counts=candidate.counts,
                recommendation_ids=[recommendation_id],
            )
        )
        ordered = sorted(positions[row.id] for row in candidate.rows)
        mask = np.zeros(len(rows), dtype=np.bool_)
        mask[ordered] = True
        matches[issue_id] = np.packbits(mask, bitorder="little").tobytes()
        indices = (
            [index] if index is not None else range(min(len(columns), EVIDENCE_COLUMNS))
        )
        examples[issue_id] = [
            Evidence(
                row_id=rows[position].id,
                position=position + 1,
                values=[
                    EvidenceValue(
                        column_id=columns[i].id, value=display(rows[position].values[i])
                    )
                    for i in indices
                ],
            )
            for position in islice(ordered, EXAMPLE_LIMIT)
        ]
        median = (
            subtype == "missing"
            and column
            and finite_count
            and not identifier_name(column.name)
        )
        recommendations[issue_id] = Recommendation(
            id=recommendation_id,
            issue_id=issue_id,
            column_ids=column_ids,
            action="Review options for missing measurements" if median else rule.action,
            family="median_imputation" if median else rule.family,
            estimated_affected=affected,
            rationale=(
                "Median imputation is one option when a robust typical value suits the analysis."
                if median
                else rule.explanation
            ),
            preconditions=(
                "Confirm the variable is a measurement and that a median is appropriate for the analysis."
                if median
                else "Confirm the meaning and intended representation with the source."
            ),
            risks=(
                "Imputation can hide missingness and distort variation or relationships."
                if median
                else rule.risk
            ),
            alternatives=(
                "Keep gaps and document them, recover the original measurements, or compare a justified imputation method."
                if median
                else "Keep the stored values and document the finding, or correct the source."
            ),
        )
        if column:
            evidence = column.type_evidence
            tip = recommendations[issue_id]
            if evidence and evidence.parse_success_rate is not None:
                tip.rationale += f" Suggested role: {evidence.role}. Stored parse coverage: {evidence.parse_success_rate:.1%}."
                if evidence.role == "identifier":
                    tip.risks += " Preserve formatting and avoid treating identifiers as quantities."
            if median:
                from app.exploration.values import binary64

                values = np.array(
                    [
                        n
                        for row in rows
                        if not (
                            column.missing_policy
                            and column.missing_policy.matches(row.values[index])
                        )
                        and (n := binary64(row.values[index])) is not None
                    ]
                )
                if len(values) >= 4:
                    scaled = values / (np.max(abs(values)) or 1.0)
                    q1, q2, q3 = np.quantile(scaled, [0.25, 0.5, 0.75])
                    if q3 > q1:
                        skew = ((q3 - q2) - (q2 - q1)) / (q3 - q1)
                        tip.rationale += f" Quartile skewness {skew:.2f} across {len(values)} observations."
                        if abs(skew) > 0.2:
                            tip.alternatives += " Compare median and group fills given the asymmetric quartiles."
        return issue_id

    if profile.duplicate_excess and columns:
        record(
            Candidate(
                "duplicates",
                duplicates(rows),
                len(rows),
                {
                    "groups": profile.duplicate_groups,
                    "group_rows": profile.duplicate_group_rows,
                },
            )
        )
    checked = inconsistent = native = invalid = 0
    for index, column in enumerate(columns):
        result = detect_column(rows, index, column)
        checked += result.categorical_checked
        inconsistent += result.whitespace_failures
        native += result.native_checked
        invalid += result.native_failures
        for candidate in result.candidates:
            record(candidate, index, result.finite_observations)
            for key, value in candidate.counts.items():
                placeholders[key] += value
        for result_outlier in result.outliers:
            metric = result_outlier.metric
            if result_outlier.rows:
                metric.issue_id = record(
                    Candidate(metric.method, result_outlier.rows, metric.observations),
                    index,
                )
            outliers.append(metric)
    rank = {"high": 0, "medium": 1, "low": 2, "informational": 3}
    issues.sort(
        key=lambda item: (
            rank[item.priority],
            rank[item.severity],
            -(item.percent or 0),
        )
    )
    score, dimensions = score_quality(profile, checked, inconsistent, native, invalid)
    assessment = Assessment(
        dataset_id=profile.dataset_id,
        version_id=profile.version.id,
        methodology_version=METHODOLOGY,
        explanation=EXPLANATION,
        score=score,
        dimensions=dimensions,
        issues=issues,
        columns=columns,
        missing_cells=profile.missing_cells,
        physical_missing_cells=profile.physical_missing_cells,
        policy_missing_cells=profile.policy_missing_cells,
        missing_percent=profile.missing_percent,
        missing_like=sum(placeholders.values()),
        **placeholders,
        duplicate_excess=profile.duplicate_excess,
        duplicate_groups=profile.duplicate_groups,
        duplicate_group_rows=profile.duplicate_group_rows,
    )
    return Quality(assessment, examples, matches, recommendations, outliers)


def matching_rows(
    rows: tuple[SnapshotRow, ...], mask: bytes
) -> tuple[SnapshotRow, ...]:
    return tuple(
        row for index, row in enumerate(rows) if mask[index // 8] & (1 << (index % 8))
    )
