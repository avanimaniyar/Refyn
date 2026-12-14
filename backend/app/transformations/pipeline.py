"""Portable steps are resolved against each intermediate schema, never global IDs."""

from dataclasses import replace
from hashlib import sha256
from typing import Literal

from pydantic import Field, JsonValue, ValidationError

from app.ingestion.validation import ImportErrorResponse
from app.quality.checks import Rule, validate_rule

from .catalog import OPERATIONS
from .cleaning.common import Strict, invalid
from .engine import Draft, execute
from .preparation import gap
from .restore import RESTORE, restore
from .schemas import PreviewRequest

PIPELINE = RESTORE.model_copy(
    update={
        "id": "pipeline",
        "name": "Apply pipeline",
        "category": "pipeline",
        "description": "Rebuild from the immutable import.",
        "portability": "conditional",
        "warnings": [
            "This replaces the active result with a rebuild from the original import."
        ],
    }
)


class Expected(Strict):
    name: str = Field(min_length=1, max_length=128)
    logical_type: str = Field(max_length=32)
    role: str | None = Field(default=None, max_length=64)
    missing: int = Field(ge=0)


class Step(Strict):
    operation: str = Field(max_length=64)
    schema_version: int
    parameters: dict[str, JsonValue]
    enabled: bool = True
    fit: Literal["reuse", "refit"] = "refit"
    bound: bool = False


class Recipe(Strict):
    derived_input: dict[str, JsonValue] | None = None
    schema_version: Literal[1]
    inputs: list[Expected] = Field(min_length=1, max_length=100)
    steps: list[Step] = Field(max_length=24)
    rules: list[Rule] = Field(default_factory=list, max_length=12)
    bindings: dict[str, str] = Field(default_factory=dict, max_length=100)


class Evidence(Strict):
    version: str
    operation: str
    impact: list[dict[str, JsonValue]] | None
    affected: int | None
    steps: list[dict[str, JsonValue]]
    checks: list[dict[str, JsonValue]]
    warnings: list[str]


class Project(Strict):
    lineage: dict[str, JsonValue] | None = None
    project_version: Literal[1]
    recipe: Recipe
    evidence: list[Evidence] = Field(max_length=100)


def parse_recipe(raw):
    try:
        if "project_version" in raw:
            return Project.model_validate(raw).recipe
        return Recipe.model_validate(raw)
    except ValidationError as exc:
        raise invalid(
            "Invalid recipe or project schema. Check versions, fields and step limits."
        ) from exc


def inputs(snapshot, columns):
    return [
        Expected(
            name=c.name,
            logical_type=c.logical_type,
            role=c.type_evidence.role if c.type_evidence else None,
            missing=sum(gap(r.values[i], c) for r in snapshot.rows),
        )
        for i, c in enumerate(columns)
    ]


def dataset_bound(p):
    return bool(
        p.get("mode_row_id")
        or p.get("row_ids")
        or any(m.get("source_row_id") for m in p.get("mappings", []))
    )


def selectors(p, resolve):
    """Convert only registered selector positions, leaving literal strings alone."""
    out = dict(p)
    for k in ("column_id", "other"):
        if p.get(k) is not None:
            out[k] = resolve(p[k])
    for k in ("column_ids", "groups", "additional"):
        if k in p:
            if not isinstance(p[k], list):
                raise ValueError
            out[k] = [resolve(v) for v in p[k]]
    for k in ("conditions", "keys"):
        if k in p:
            if not isinstance(p[k], list):
                raise ValueError
            out[k] = [{**v, "column_id": resolve(v["column_id"])} for v in p[k]]
    return out


def assess(recipe, snapshot, columns, limits):
    errors, warnings = [], []
    if recipe.derived_input:
        warnings.append(
            "This recipe starts after a join or append. Supply the combined input separately."
        )
    actual = {v.name: v for v in inputs(snapshot, columns)}
    mapping = {c.name: recipe.bindings.get(c.name, c.name) for c in recipe.inputs}
    if (
        len(mapping) != len(recipe.inputs)
        or len(set(mapping.values())) != len(mapping)
        or recipe.bindings.keys() - mapping.keys()
    ):
        errors.append("Input bindings must be unique and refer to declared columns.")
    for c in recipe.inputs:
        other = actual.get(mapping[c.name])
        if not other:
            errors.append(f"Missing input: {c.name}. Choose a binding.")
        elif c.logical_type != other.logical_type:
            errors.append(
                f"{c.name}: expected {c.logical_type}, found {other.logical_type}."
            )
        else:
            if c.role != other.role:
                warnings.append(
                    f"{c.name}: role changed from {c.role} to {other.role}."
                )
            if c.missing != other.missing:
                warnings.append(
                    f"{c.name}: missing count changed from {c.missing} to {other.missing}."
                )
    if actual.keys() - set(mapping.values()):
        errors.append(
            "Unexpected input columns. Use a matching import or update the input schema."
        )
    available = dict(mapping)
    lineage = []
    for i, s in enumerate(recipe.steps, 1):
        if not s.enabled:
            continue
        op = OPERATIONS.get(s.operation)
        if not op or not op.info.supports_schema(s.schema_version):
            errors.append(f"Step {i}: unsupported operation or version.")
            continue
        sources = []

        def resolve(name, available=available, sources=sources):
            if name not in available:
                raise KeyError(name)
            sources.append(name)
            return "a" * 32

        p = s.parameters
        try:
            if "column_name" in p:
                raise ValueError
            parsed = op.parse(selectors(p, resolve))
            if (
                s.operation == "derive_column"
                and parsed.fitted
                and (
                    not isinstance(parsed.fitted.get("labels", []), list)
                    or len(parsed.fitted.get("labels", [])) > 100
                )
            ):
                raise ValueError
            if s.operation == "derive_column" and s.fit == "reuse":
                from .features import reuse_fit

                reuse_fit(parsed)
            if s.bound or dataset_bound(p):
                errors.append(
                    f"Step {i}: dataset-bound row selection. Disable or replace it."
                )
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            IndexError,
            OverflowError,
            ImportErrorResponse,
        ):
            errors.append(f"Step {i}: invalid parameters or missing upstream column.")
            continue
        added = []
        if s.operation == "rename_column":
            del available[p["column_id"]]
            added = [p["new_name"]]
        elif s.operation in {"select_columns", "drop_columns", "reorder_columns"}:
            if s.operation == "reorder_columns" and set(sources) != set(available):
                errors.append(f"Step {i}: reorder must include every column.")
            elif s.operation == "drop_columns":
                available = {k: v for k, v in available.items() if k not in sources}
            else:
                available = {k: available[k] for k in sources}
        elif s.operation == "group_impute" and p.get("indicator"):
            added = [p["indicator"]]
        elif s.operation == "derive_column":
            m = p["method"]
            fit = p.get("fitted") or {}
            if m in {"ordinal", "frequency", "one_hot"} and p["column_id"] in mapping:
                pos = next(
                    (
                        j
                        for j, c in enumerate(columns)
                        if c.name == mapping[p["column_id"]]
                    ),
                    None,
                )
                if pos is not None:
                    labels = set(fit.get("labels", []))
                    unseen = {
                        r.values[pos]
                        for r in snapshot.rows
                        if isinstance(r.values[pos], str)
                        and not gap(r.values[pos], columns[pos])
                    } - labels
                    if unseen:
                        warnings.append(
                            f"Step {i}: {len(unseen)} input labels outside the recorded vocabulary. Preview checks the intermediate values."
                        )
            if m in {"one_hot", "split"}:
                n = (
                    p.get("parts", 2)
                    if m == "split"
                    else len(fit.get("labels", [])) or 16
                )
                if m == "one_hot" and s.fit == "refit":
                    warnings.append(
                        f"Step {i}: one-hot width is estimated until refit."
                    )
                added = [f"{p['name']}_{k + 1}" for k in range(n)]
            else:
                added = [p["name"]]
        for name in added:
            if name in available or name in available.values():
                errors.append(f"Step {i}: output name already exists.")
            available[name] = name
        if (
            len(available) > limits.columns
            or len(available) * len(snapshot.rows) > limits.cells
        ):
            warnings.append(
                f"Step {i}: estimated shape exceeds limits. Exact shape enforced during preview."
            )
        lineage.append({"step": i, "sources": sources, "outputs": added})
    return {
        "errors": errors,
        "warnings": warnings,
        "lineage": lineage,
        "columns": len(available),
        "rows_at_most": len(snapshot.rows),
    }


def run(request, base, current, original, columns, limits, measure=None):
    recipe = parse_recipe(request.parameters)
    report = assess(recipe, original, columns, limits)
    if report["errors"]:
        raise invalid(report["errors"][0])
    if not any(s.enabled for s in recipe.steps):
        raise invalid("Enable at least one operation.")
    snap = original
    aliases = {c.name: recipe.bindings.get(c.name, c.name) for c in recipe.inputs}
    ledger = []
    warnings = list(report["warnings"])
    work = 0
    for i, step in enumerate(recipe.steps, 1):
        if not step.enabled:
            continue
        work += len(snap.rows) * len(columns)
        if work > 8_000_000:
            raise invalid("Pipeline exceeds eight million input cell visits.")
        ids = {c.name: c.id for c in columns}

        def resolve(name, aliases=aliases, ids=ids, i=i):
            if name not in aliases or aliases[name] not in ids:
                raise invalid(f"Step {i}: unresolved dependency.")
            return ids[aliases[name]]

        params = selectors(step.parameters, resolve)
        if step.operation == "derive_column" and step.fit == "refit":
            params.pop("fitted", None)
        if step.operation == "convert_type" and step.schema_version == 1:
            params.setdefault("numeric_locale", "plain")
        child = PreviewRequest(
            dataset_id=request.dataset_id,
            version_id=sha256(f"{request.version_id}/{i}".encode()).hexdigest()[:32],
            operation=step.operation,
            parameters=params,
        )
        draft = execute(child, snap, columns, limits, reuse=step.fit == "reuse")
        names = {v: k for k, v in ids.items()}
        reverse = {v: k for k, v in aliases.items()}
        step.parameters = selectors(
            draft.parameters,
            lambda identity, names=names, reverse=reverse: reverse[names[identity]],
        )
        result = draft.execution
        old = {c.id: c.name for c in columns}
        outputs = [c.name for c in result.columns if old.get(c.id) != c.name]
        report["lineage"][len(ledger)]["outputs"] = outputs
        warnings.extend(f"Step {i}: {w}" for w in result.warnings)
        ledger.append(
            {
                "step": i,
                "operation": step.operation,
                "affected": draft.changes.affected_rows,
                "outputs": outputs,
                "assumptions": list(result.warnings),
                "fit": step.fit if step.operation == "derive_column" else None,
                "impact": measure(snap, columns, draft) if measure else [],
                "generated": [
                    c.name for c in result.columns if c.id not in ids.values()
                ],
            }
        )
        snap, columns = result.snapshot, result.columns
        remaining = {c.name for c in columns}
        aliases = {k: v for k, v in aliases.items() if v in remaining}
        for c in columns:
            if old.get(c.id) != c.name:
                aliases[c.name] = c.name
    checks = []
    for rule in recipe.rules:
        bound = rule.model_copy(
            update={
                "column": aliases.get(rule.column, rule.column),
                "other": aliases.get(rule.other, rule.other),
            }
        )
        checked = validate_rule(bound, snap, columns, 1)
        checks.append(
            {
                "column": rule.column,
                "kind": rule.kind,
                "violations": checked["violations"],
                "skipped": checked["skipped"],
            }
        )
    if len(recipe.model_dump_json().encode()) > 60000:
        raise invalid("Fitted recipe exceeds the 60 KB limit.")
    final = restore({}, base, current, snap, columns, request.version_id)
    execution = replace(
        final.execution,
        warnings=tuple(warnings),
        summary={
            "Enabled steps": len(ledger),
            "Ledger": ledger,
            "Checks": checks,
            "Lineage": report["lineage"],
        },
    )
    return Draft(
        PIPELINE,
        recipe.model_dump(mode="json"),
        execution,
        final.changes,
        final.examples,
        current != columns,
    )
