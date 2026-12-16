from datetime import datetime
from html import escape

from app.api.history import Comparison
from app.ingestion.schemas import Dataset
from app.quality.assessment import Quality
from app.storage.versions import VersionRecord

STYLE = """
:root{color-scheme:light;--ink:#30252c;--plum:#4a343c;--muted:#685d65;--line:#ded6db;
  --stone:#f3f0f1;color:var(--ink);background:#f3f2f1;font:15px/1.5 system-ui,sans-serif}
*{box-sizing:border-box}
body{margin:0}
.document{max-width:72rem;margin:2rem auto;padding:2.25rem 2.75rem;background:#fff;border:1px solid var(--line)}
header{padding-bottom:1.1rem;border-bottom:1px solid var(--line)}
.brand{font:2.35rem/1 Georgia,serif;color:var(--plum);margin:0 0 .8rem}
h1,h2,h3{color:var(--plum);line-height:1.24;margin:0;break-after:avoid-page}
h1{font-size:2rem}
h2{font-size:1.23rem}
h3{font-size:1rem;margin-top:.95rem}
section{margin-top:1.4rem}
p{margin:.38rem 0 .62rem;orphans:2;widows:2}
.meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:.2rem .8rem;margin:.42rem 0}
.dataset-name{font-size:1.07rem;overflow-wrap:anywhere}
.version{color:var(--plum);white-space:nowrap}
small,.muted,.print-instructions{color:var(--muted)}
.print-instructions{font-size:.85rem;margin:.28rem 0 0}
.summary{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:0;margin:.65rem 0 0;
  padding:.5rem .65rem;background:var(--stone);border-top:1px solid var(--line);break-inside:avoid-page}
.summary div{padding:.32rem .55rem}
.summary dt{color:var(--muted);font-size:.82rem}
.summary dd{margin:.16rem 0 0;font-size:1.05rem;font-weight:650;color:var(--plum);font-variant-numeric:tabular-nums}
.table-wrap{width:100%;overflow-x:auto;margin:.45rem 0 .72rem}
table{border-collapse:collapse;width:100%;font-size:.91rem}
th,td{border-bottom:1px solid var(--line);padding:.34rem .53rem;text-align:left;vertical-align:top}
th{background:var(--stone);font-weight:650;word-break:normal}
td{overflow-wrap:anywhere}
.number{white-space:nowrap;text-align:right;font-variant-numeric:tabular-nums}
.dimension{min-width:8.2rem;white-space:nowrap}
.dimensions th:nth-child(4){min-width:7rem}
.dimensions th:nth-child(5){width:43%}
.schema th:first-child,.metrics th:first-child,.structure th:first-child{width:54%}
.rules th:nth-child(2){width:57%}
.findings th:first-child{width:26%}
.recommendations th{width:25%}
.extremes th:first-child{width:32%}
.extremes th:nth-child(2),.operations th:first-child{white-space:nowrap}
.operations th:nth-child(3){width:26%}
.changes{margin:.4rem 0 .65rem;padding-inline-start:1.25rem}
.changes li{margin:.18rem 0}
.comparison-tables{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}
.comparison-tables>div{min-width:0}
.comparison-tables h3{margin-top:.35rem}
@media(max-width:740px){
  .document{margin:.7rem;padding:1.15rem}
  .summary{grid-template-columns:repeat(2,minmax(0,1fr))}
  .comparison-tables{display:block}
  h1{font-size:1.6rem}
}
@media print{
  @page{size:A4;margin:13mm 14mm}
  :root{background:#fff;font-size:10pt;color:#231d21}
  .document{max-width:none;margin:0;padding:0;border:0}
  .print-instructions{display:none}
  header{padding-bottom:.6rem;break-inside:avoid-page;break-after:avoid-page}
  .brand{font-size:1.85rem;margin-bottom:.42rem}
  h1{font-size:1.65rem}
  section{margin-top:.85rem}
  h3{margin-top:.6rem}
  p{margin:.28rem 0 .42rem}
  .summary{grid-template-columns:repeat(5,minmax(0,1fr));margin-top:.36rem;padding:.22rem .35rem}
  .summary div{padding:.2rem .33rem}
  .table-wrap{overflow:visible;margin:.3rem 0 .47rem}
  table{font-size:.88rem}
  th,td{padding:.24rem .36rem}
  thead{display:table-header-group;break-inside:avoid-page;break-after:avoid-page}
  tr,li{break-inside:avoid-page}
  .comparison-tables{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.75rem}
  .comparison-tables th:first-child{width:52%}
}
"""

METHODS = {"iqr": "IQR", "zscore": "Z-score"}


def display(value: object) -> str:
    if value is None:
        value = "Unavailable"
    elif type(value) is int:
        value = f"{value:,}"
    return escape(str(value), quote=True)


def score(value: float | None, suffix: str = "%", *, signed: bool = False) -> str:
    if value is None:
        return "Unavailable"
    if value and abs(value) < 0.0001:
        return f"{value:+.3g}{suffix}" if signed else f"{value:.3g}{suffix}"
    precision = f"{value:+.4f}" if signed and value else f"{value:.4f}"
    whole, fraction = precision.split(".")
    return f"{whole}.{fraction.rstrip('0').ljust(2, '0')}{suffix}"


def timestamp(value: datetime) -> str:
    offset = value.strftime("%z")
    zone = (
        "UTC"
        if offset == "+0000"
        else f"UTC{offset[:3]}:{offset[3:5]}"
        if offset
        else "Timezone unavailable"
    )
    return f"{value:%d %b %Y, %H:%M:%S} {zone}"


def table(
    headers, rows, *, kind: str, numeric: tuple[int, ...] = (), dimension: bool = False
) -> str:
    def style(index: int) -> str:
        if index in numeric:
            return ' class="number"'
        return ' class="dimension"' if index == 0 and dimension else ""

    head = "".join(
        f'<th scope="col"{style(i)}>{display(value)}</th>'
        for i, value in enumerate(headers)
    )
    body = "".join(
        "<tr>"
        + "".join(f"<td{style(i)}>{display(value)}</td>" for i, value in enumerate(row))
        + "</tr>"
        for row in rows
    )
    if not body:
        return '<p class="muted">No applicable rules.</p>'
    return f'<div class="table-wrap"><table class="{kind}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def ledger_text(item: VersionRecord) -> str:
    meta = item.transformation
    if not meta:
        return "Evidence unavailable"
    lines = [f"{m['metric']} {m['before']} to {m['after']}" for m in meta.impact or []]
    if not lines:
        lines.append("Evidence unavailable")
    for entry in meta.summary.get("Ledger", []):
        lines.append(
            f"Step {entry['step']} {entry['operation']}, {entry['affected']} affected rows"
        )
        if entry.get("outputs"):
            lines.append("Outputs " + ", ".join(entry["outputs"]))
        if entry.get("fit"):
            lines.append("Fit strategy " + entry["fit"])
    for check in meta.summary.get("Checks", []):
        lines.append(
            f"{check['column']} {check['kind']} violations {check['violations']}"
        )
    return " | ".join(lines)


def report(
    dataset: Dataset,
    quality: Quality,
    comparison: Comparison,
    history: list[VersionRecord],
    now: datetime,
) -> bytes:
    current = quality.assessment
    baseline, selected = comparison.before, comparison.after
    version = dataset.active_version
    columns = {column.id: column.name for column in current.columns}
    applicable = sum(item.applicable for item in current.dimensions)
    summary = (
        ("Dataset dimensions", f"{version.row_count:,} × {version.column_count:,}"),
        ("Structural quality", score(current.score)),
        ("Confirmed missing cells", current.physical_missing_cells),
        ("Excluded by analytical policy", current.policy_missing_cells),
        ("Duplicate excess", current.duplicate_excess),
        ("Applicable dimensions", f"{applicable} of {len(current.dimensions)}"),
    )
    executive = "".join(
        f"<div><dt>{display(label)}</dt><dd>{display(value)}</dd></div>"
        for label, value in summary
    )
    schema = table(
        ("Column", "Logical type"),
        ((column.name, column.logical_type) for column in current.columns),
        kind="schema",
    )
    dimensions = table(
        (
            "Dimension",
            "Score",
            "Applicable",
            "Passing / applicable",
            "Unavailable reason",
        ),
        (
            (
                item.key.title(),
                score(item.score),
                "Yes" if item.applicable else "No",
                f"{item.numerator:,} / {item.denominator:,}",
                item.unavailable_reason or "—",
            )
            for item in current.dimensions
        ),
        kind="dimensions",
        numeric=(1, 3),
        dimension=True,
    )
    rules = table(
        ("Dimension", "Rule", "Passing", "Applicable"),
        (
            (item.key.title(), rule.description, rule.numerator, rule.denominator)
            for item in current.dimensions
            for rule in item.rules
        ),
        kind="rules",
        numeric=(2, 3),
        dimension=True,
    )
    missing = table(
        ("Measure", "Count"),
        (
            ("Confirmed missing cells", current.physical_missing_cells),
            ("Excluded by analytical policy", current.policy_missing_cells),
            ("Missing-like values", current.missing_like),
            ("Empty strings", current.empty_strings),
            ("Whitespace-only values", current.whitespace_only),
            ("Placeholder tokens", current.placeholder_tokens),
            ("Duplicate excess", current.duplicate_excess),
            ("Duplicate groups", current.duplicate_groups),
            ("Rows in duplicate groups", current.duplicate_group_rows),
        ),
        kind="counts",
        numeric=(1,),
    )
    findings = (
        table(
            ("Finding", "Columns", "Affected", "Applicable", "Score contribution"),
            (
                (
                    issue.title,
                    ", ".join(
                        columns[key] for key in issue.column_ids if key in columns
                    )
                    or "Dataset",
                    issue.affected,
                    issue.applicable,
                    "Yes" if issue.scores else "Advisory",
                )
                for issue in current.issues
                if issue.category != "outliers"
            ),
            kind="findings",
            numeric=(2, 3),
        )
        if any(issue.category != "outliers" for issue in current.issues)
        else "<p>No quality findings.</p>"
    )
    recommendations = (
        table(
            ("Action", "Rationale", "Risks", "Alternatives"),
            (
                (item.action, item.rationale, item.risks, item.alternatives)
                for item in quality.recommendations.values()
            ),
            kind="recommendations",
        )
        if quality.recommendations
        else "<p>No advisory recommendations for this version.</p>"
    )
    extremes = (
        table(
            ("Column", "Method", "Eligible", "Flagged", "Availability"),
            (
                (
                    columns.get(item.column_id, "Column"),
                    METHODS.get(item.method, item.method),
                    item.observations,
                    item.flagged,
                    item.reason or "Applicable",
                )
                for item in quality.outliers
            ),
            kind="extremes",
            numeric=(2, 3),
        )
        if quality.outliers
        else "<p>No numerical outlier assessments.</p>"
    )
    operations = (
        table(
            ("Version", "Operation", "Timestamp", "Changes", "Statistical ledger"),
            (
                (
                    item.version.number,
                    item.transformation.name if item.transformation else item.operation,
                    timestamp(item.version.created_at),
                    ", ".join(
                        f"{key.replace('_', ' ')} {value:,}"
                        for key, value in (
                            item.transformation.changes.items()
                            if item.transformation
                            else []
                        )
                        if type(value) is int and value > 0
                    ),
                    ledger_text(item),
                )
                for item in history
            ),
            kind="operations",
        )
        if history
        else "<p>The selected version is the original import.</p>"
    )
    measures = (
        ("Rows", baseline.version.row_count, selected.version.row_count),
        ("Columns", baseline.version.column_count, selected.version.column_count),
        ("Confirmed missing cells", baseline.missing_cells, selected.missing_cells),
        ("Missing-like values", baseline.missing_like, selected.missing_like),
        ("Duplicate excess", baseline.duplicate_excess, selected.duplicate_excess),
        ("Structural quality", baseline.score, selected.score),
    )
    metrics = table(
        ("Measure", baseline.version.number, selected.version.number),
        (
            (*row[:1], score(row[1]), score(row[2]))
            if row[0] == "Structural quality"
            else row
            for row in measures
        ),
        kind="metrics",
        numeric=(1, 2),
    )
    changes = comparison.changes.model_dump(exclude={"before", "after"})
    structure = table(
        ("Change", "Result"),
        (
            (
                key.replace("_", " ").capitalize(),
                ("Yes" if value else "No") if isinstance(value, bool) else value,
            )
            for key, value in changes.items()
        ),
        kind="structure",
    )
    highlights = [
        f"{label} {display(before)} → {display(after)}"
        for label, before, after in measures
        if before != after and label != "Structural quality"
    ]
    highlights.extend(
        f"{key.replace('_', ' ').capitalize()}{f' {value:,}' if type(value) is int else ''}"
        for key, value in changes.items()
        if value and not key.startswith("affected_")
    )
    highlight_html = (
        '<ul class="changes">'
        + "".join(f"<li>{item}</li>" for item in highlights)
        + "</ul>"
        if highlights
        else "<p>No structural or count changes between these versions.</p>"
    )
    coverage = (
        "Applicable rules or coverage differ between these versions."
        if comparison.coverage_changed
        else "Applicable rule coverage matches."
    )
    filename = display(dataset.filename)
    number = display(version.number)
    difference = score(comparison.score_difference, " percentage points", signed=True)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{filename} · {number} · Refyn</title><style>{STYLE}</style></head><body>
<main class="document">
<header><p class="brand">refyn</p><h1>Data quality report</h1>
<p class="meta"><strong class="dataset-name">{filename}</strong><span class="version">Selected version {number}</span></p>
<small>Generated <time datetime="{display(now.isoformat())}">{display(timestamp(now))}</time></small>
<p class="print-instructions">Print this page to save a PDF.</p></header>
<section><h2>Executive summary</h2><dl class="summary">{executive}</dl></section>
<section><h2>Dataset schema</h2><p>{version.row_count:,} rows · {version.column_count:,} columns</p>{schema}</section>
<section><h2>Quality dimensions</h2><p><strong>{score(current.score)}</strong> · {display(current.methodology_version)}</p>
{dimensions}<h3>Rule applicability and coverage</h3>{rules}</section>
<section><h2>Missing values and duplicates</h2>{missing}</section>
<section><h2>Quality findings</h2>{findings}<h3>Advisory recommendations</h3>{recommendations}</section>
<section><h2>Potential statistical outliers</h2>
<p>Statistical extremes may be legitimate observations. They are excluded from the quality score.</p>{extremes}</section>
<section><h2>Original and selected version</h2><p>Score difference <strong>{difference}</strong>. {coverage}</p>
{highlight_html}<div class="comparison-tables">
<div><h3>Complete metric comparison</h3>{metrics}</div><div><h3>Complete structural comparison</h3>{structure}</div>
</div></section>
<section><h2>Applied operations</h2>{operations}</section>
<section class="method"><h2>Method and limitations</h2><p>{display(current.explanation)}</p>
<p>Completeness, uniqueness, consistency and validity use applicable opportunities. The overall score reweights applicable dimensions. Missing-like text remains distinct from confirmed missing cells. IQR and Z-score results depend on eligible finite observations and may be unavailable.</p>
<p>Raw rows, example values and operation parameters are omitted.</p></section>
</main></body></html>""".encode()
