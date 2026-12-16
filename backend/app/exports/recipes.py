"""Export active history as a name-bound workflow without source rows."""

import json

from app.exploration.service import schema
from app.exports.bundle import history_records
from app.transformations.cleaning.common import invalid
from app.transformations.pipeline import (
    Recipe,
    Step,
    dataset_bound,
    inputs,
    parse_recipe,
    selectors,
)


def package(service, token, dataset_id, version_id):
    store = service.store
    with store.lock:
        owner, active, manifest = store.owned_dataset(token, dataset_id)
        version = manifest.version(version_id)
        data = manifest.public(store.expires(owner)).model_copy(
            update={"active_version": manifest.version(manifest.original_id)}
        )
        original = store.versions.read(active.path, data.active_version)
        columns = schema(data, original)
        records = history_records(active.path, manifest, version.id)
        names = {c.id: c.name for c in columns}
        recipe = Recipe(schema_version=1, inputs=inputs(original, columns), steps=[])
        evidence = []
        for record in records:
            meta = record.transformation
            if not meta:
                raise invalid("A legacy step has no schema metadata.")
            evidence.append(
                {
                    "version": record.version.number,
                    "operation": record.operation,
                    "impact": meta.impact,
                    "affected": meta.changes.get("affected_rows"),
                    "steps": meta.summary.get("Ledger", []),
                    "checks": meta.summary.get("Checks", []),
                    "warnings": meta.warnings,
                }
            )
            if record.operation == "restore_original":
                recipe.steps = []
                recipe.rules = []
            elif record.operation == "pipeline":
                prior = parse_recipe(record.parameters)
                aliases = dict(prior.bindings)
                recipe.steps = []
                generated = {
                    entry["step"]: entry["outputs"]
                    for entry in meta.summary.get("Ledger", [])
                    if "outputs" in entry
                }
                for index, step in enumerate(prior.steps, 1):
                    if step.enabled:
                        step.parameters = selectors(
                            step.parameters,
                            lambda n, aliases=aliases: aliases.get(n, n),
                        )
                        for output in generated.get(index, []):
                            aliases.pop(output, None)
                    recipe.steps.append(step)
                recipe.rules = [
                    rule.model_copy(
                        update={
                            "column": aliases.get(rule.column, rule.column),
                            "other": aliases.get(rule.other, rule.other),
                        }
                    )
                    for rule in prior.rules
                ]
            else:
                try:
                    params = selectors(record.parameters, names.__getitem__)
                except KeyError as exc:
                    raise invalid("Unresolved historical column reference.") from exc
                recipe.steps.append(
                    Step(
                        operation=record.operation,
                        schema_version=meta.schema_version,
                        parameters=params,
                        bound=dataset_bound(params),
                    )
                )
            names = {
                c.id: c.name
                for c in store.versions.read(
                    active.path, record.version, limit=0
                ).columns
            }
        if len(recipe.steps) > 24 or len(recipe.model_dump_json().encode()) > 60000:
            raise invalid("Recipe exceeds 24 steps or 60 KB. Use exact replay.")
        result = {
            "project_version": 1,
            "recipe": recipe.model_dump(mode="json"),
            "evidence": evidence,
        }
        if len(json.dumps(result, ensure_ascii=False).encode()) > 512000:
            raise invalid("Project exceeds 512 KB. Use exact replay.")
        return data, result
