"""Fixed handlers emit code. User fields occur only inside serialized literals."""

import json
from pathlib import Path

from .portable_helpers import __file__ as helper_path

HANDLERS = {
    "rename_column": """df = df.rename(columns={key: p['new_name']})
if key in policies:
    policies[p['new_name']] = policies.pop(key)""",
    "drop_columns": "df = df.drop(columns=p['column_ids'])",
    "select_columns": "df = df.loc[:, [c for c in df if c in p['column_ids']]].copy()",
    "reorder_columns": "df = df.loc[:, p['column_ids']].copy()",
    "remove_duplicates": "df = df.drop_duplicates(subset=p.get('column_ids') or None, keep=p['keep']).copy()",
    "remove_missing_rows": "df = df.dropna(subset=p['column_ids'], how=p['match']).copy()",
    "clean_text": r"""action = {'trim': str.strip, 'lower': str.lower, 'upper': str.upper, 'title': str.title,
          'normalize_whitespace': lambda v: re.sub(r'\s{2,}', ' ', v)}[p['method']]
df[key] = df[key].map(lambda v: action(v) if isinstance(v, str) else v)""",
    "set_missing_policy": "policies[key] = p['policy']",
    "map_categories": """mapping = {m['source_text']: m['target']['value'] for m in p['mappings']}
df[key] = df[key].map(lambda v: mapping.get(v, v))""",
    "derive_column": "feature(df, p, policies)",
    "group_impute": "fill_groups(df, p, policies)",
    "convert_placeholders": """def placeholder(v):
    if not isinstance(v, str):
        return False
    if p['match']=='empty':
        return not v
    if p['match']=='whitespace':
        return v.isspace()
    return v == p['value'] if p.get('case_sensitive', True) else v.casefold() == p['value'].casefold()
df.loc[df[key].map(placeholder), key] = None""",
    "fill_missing": """method = p['method']
if method in ('forward', 'backward'):
    df[key] = df[key].ffill() if method=='forward' else df[key].bfill()
elif df[key].isna().any():
    replacement = statistic(df[key].dropna().tolist(), method)
    if replacement is None:
        raise ValueError('No unique mode')
    df.loc[df[key].isna(), key] = replacement""",
    "find_replace": """def replace_text(v):
    if not isinstance(v, str):
        return v
    a, b = p['source']['value'], p['replacement']['value']
    return v.replace(a,b) if p['method']=='substring' else b if v==a else v
df[key] = df[key].map(replace_text)""",
}
BLOCKED = {
    "treat_outliers",
    "convert_type",
    "parse_format_date",
    "filter_rows",
    "sort_rows",
}
CONTRACT = """Readable approximation for the same input. Requires Python 3.13+, pandas and openpyxl for Excel.
CSV is read as text. JSON expects flat records. Absent fields and nulls collapse.
Excel inference, mixed types, Unicode versions, date parsing and decimal rounding can differ.
Features reuse recorded statistics. Standard scaling uses population deviation, robust scaling uses median and IQR.
Group statistics are recomputed. Split training data before fitting to avoid leakage.
CSV output loses types. Treat untrusted spreadsheet formulas as text. Use exact replay for verified identity."""


def unsupported_steps(dataset, recipe):
    issues = []
    if recipe.rules:
        issues.append(
            "Custom validation rules require Refyn. Export the project instead."
        )
    for i, s in enumerate(recipe.steps, 1):
        if not s.enabled:
            continue
        p = s.parameters
        if (
            s.bound
            or s.operation not in HANDLERS
            or (
                s.operation == "fill_missing"
                and (p.get("method") == "custom" or p.get("mode_value") is not None)
            )
            or (
                s.operation == "find_replace"
                and (
                    not p.get("case_sensitive", True)
                    or any(p[k]["kind"] != "text" for k in ("source", "replacement"))
                )
            )
        ):
            issues.append(f"Step {i}: {s.operation} requires exact replay.")
    return issues


def generate(dataset, recipe, notebook):
    if unsupported_steps(dataset, recipe):
        raise ValueError("Unsupported workflow")
    helpers = Path(helper_path).read_text(encoding="utf-8-sig")
    enabled = [s for s in recipe.steps if s.enabled]
    kinds = {s.operation for s in enabled}
    if "derive_column" not in kinds:
        helpers = helpers.split("def feature(")[0]
    if not kinds.intersection({"derive_column", "group_impute", "fill_missing"}):
        helpers = helpers.split("def gap(")[0]
    cells = []

    def add(kind, text):
        cells.append(
            {
                "id": f"refyn-{len(cells)}",
                "cell_type": kind,
                "metadata": {},
                "source": text.strip(),
                **({"execution_count": None, "outputs": []} if kind == "code" else {}),
            }
        )

    add(
        "markdown",
        "# Refyn workflow\n\n"
        + CONTRACT
        + "\n\nPlace the original beside the notebook as input."
        + dataset.format
        + ". Scripts use python workflow.py INPUT OUTPUT.csv.",
    )
    add("code", helpers)
    config = (
        "source = 'input." + dataset.format + "'\ndestination = 'prepared.csv'"
        if notebook
        else "import sys\nsource, destination = sys.argv[1:]"
    )
    add(
        "code",
        config
        + "\noptions = "
        + ascii(dataset.options.model_dump())
        + "\nnames = "
        + ascii([c.name for c in recipe.inputs])
        + "\ndf = load_frame(source, "
        + ascii(dataset.format)
        + ", options, names)\npolicies = {}\nprint('Before', df.shape, df.isna().sum())",
    )
    for i, step in enumerate(enabled, 1):
        add("markdown", f"## {i}. {step.operation.replace('_', ' ')}")
        add(
            "code",
            "p = "
            + ascii(step.parameters)
            + "\nkey = p.get('column_id')\n"
            + HANDLERS[step.operation]
            + "\nassert df.columns.is_unique",
        )
    add("markdown", "## Check the resulting shape and physical gaps before sharing")
    add(
        "code",
        "print('After', df.shape, df.isna().sum())\ndf.to_csv(destination, index=False, mode='x')",
    )
    if notebook:
        return json.dumps(
            {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {
                    "kernelspec": {
                        "name": "python3",
                        "display_name": "Python 3",
                        "language": "python",
                    }
                },
                "cells": cells,
            },
            ensure_ascii=True,
            indent=2,
        )
    return (
        "\n\n".join(
            c["source"]
            if c["cell_type"] == "code"
            else "\n".join("# " + line for line in c["source"].splitlines())
            for c in cells
        )
        + "\n"
    )
