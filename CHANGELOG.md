# Changelog

## Unreleased · v1.0.0 candidate

First planned public release. The deployed application baseline is `3a57493`.

### Data preparation
- Import CSV, Excel worksheets and JSON into temporary multi-dataset workspaces. Profile values, investigate quality findings and define analytical missingness policies.
- Preview cleaning and structural changes, inspect statistical effects and publish approved snapshots. Review history, undo or redo retained steps and reuse pipeline recipes.
- Review joins and appends before creating a separate dataset.

### Analysis and delivery
- Explore distributions, relationships, missingness and sensitivity. Assess ML inputs and compare datasets by key or distribution.
- Export results, reports and eligible replay artifacts. Run read-only DuckDB queries in local mode.
- Serve a smaller hosted profile with temporary storage, stricter quotas and SQL disabled.

See the [release draft](docs/releases/v1.0.0.md) for verification scope and limitations.
