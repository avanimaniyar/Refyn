# Product requirements — V0.1
**Refyn — Intelligent Data Preparation & Analytics Studio** is a desktop-first no-code workspace for aspiring and junior data professionals. Portfolio goal: a demonstrable full-stack application with real data science logic. No compulsory account, paid API or external account linking. Users decide; Refyn detects, explains, recommends, previews and executes.

## MVP scope and acceptance
| Area | Required capabilities |
|---|---|
| Import | CSV, XLSX (sheet selection), tabular JSON array of records, drag/drop or browse, sample datasets, validation, import settings/preview and type inference; preserve original |
| Overview | Dimensions, type breakdown, quality dimensions, findings, recommendations, dataset preview |
| Explorer | Paginated table, search/filter/sort, type indicators, column inspector, missing/issue highlights; view-only controls separate from committed operations |
| Quality | Missingness, exact/subset duplicates, potential IQR/Z-score outliers, text/category and type findings, applicable validation rules; evidence and methods; review status not a data change |
| Clean | Mean/median/mode/custom/forward/backward fill where compatible; drop affected rows/columns; exact/subset duplicate removal with keep first/last; inspect and explicitly remove selected outliers; trim/case/mapping/find-replace; convert types/date formatting with failure preview; retain/skip always available |
| Transform | Rename/drop/select/reorder columns, filter/sort rows; flat AND/OR conditions and prioritized sort keys; all changes previewed |
| Analytics | Count, missing, mean, median, mode, min/max, range, variance, SD, quartiles/IQR; categorical frequency and date range; histogram, box, bar, scatter, line, correlation heatmap; Pearson; rule-based insights; original/current comparison |
| History | Immutable original, linear snapshots, undo/redo/restore, inspect versions, operation details and structural/quality comparisons; operation-specific record previews |
| Export | CSV/XLSX/JSON, version selection and preview, HTML quality report (printable), reproducible Python script download/copy |

Single dataset per workspace; users can freely navigate after import, not a mandatory wizard. Importing replacement dataset requires warning; keep old dataset until replacement succeeds. Original/current analysis and export do not alter active state. Export allowed with remaining findings. Report includes methodology, coverage, limitations, operations and outstanding findings. Home opens directly to import; no marketing landing page in MVP.

## Sample datasets
Synthetic retail sales, synthetic messy customer records, public or synthetic housing data. Document provenance/license or generator seed and known injected issues. Use consistent fixture-derived metrics across screens. Do not use real personal records.

## Later releases
V1: multi-dataset management and joins/appends; DuckDB SQL workspace; saved recipes/checkpoints; custom rules/weights; advanced parsing, imputation, transformations (derived columns, grouping, pivot/unpivot, split/combine, date extraction, binning), compound filters/multi-sort, fuzzy duplicates, direct editing, missingness matrix, skew/kurtosis/Spearman/covariance, chart image/PDF/history/recipe exports and landing page. V2+: relational workspace, lineage, visual pipelines, ML readiness/feature engineering/benchmarking, drift, optional AI assistant/persistent workspaces. No nonfunctional future buttons in MVP.

## Milestone 07 scope

Transform supports Rename column through a computed before-and-after preview and explicit application. The original version remains preserved, and Overview, Data Explorer and Data Quality use the newly active version after apply. The operation registry, preview lifecycle and version records provide the foundation for later Clean, Transform and History milestones.

## Milestone 09 scope

Transform supports rename, drop, select and reorder columns, permanent row filtering with a flat AND/OR list, and committed sorting with prioritized keys and per-key missing placement. Explorer controls remain temporary view settings. Applying a valid preview updates the active version and preserves the earlier snapshots while the workspace is retained. A filter can produce an empty dataset while retaining its schema.

## Milestone 10 scope

History lists retained immutable versions and supports inspecting historical operations and rows without activating them. Undo and redo move the current pointer. Restore original previews a new version with V01's contents and can itself be undone. A new operation after Undo can publish only with approval to discard the listed redoable versions. Compare versions defaults to original and active and supports comparing any two retained versions, including their quality scores and rule coverage.

## Milestone 11 scope

Analytics provides read-only numerical, categorical and temporal summaries for the currently active dataset. The workspace includes histograms, IQR box plots, category bars, scatter plots, a pairwise Pearson matrix, time-series aggregation and evidence-backed insights. Analytics follows cleaning, transformation, Undo, Redo and restoration through the active-version contract. Zero-row and incompatible configurations have explicit unavailable states.

## Milestone 12 scope

Export downloads CSV, Excel and JSON for the active or any retained version. The workspace also provides a local printable HTML quality report, a machine-readable transformation history and an executable Python replay bundle. Format warnings describe representation changes, and export leaves the workspace version and snapshots intact.

## Refyn Next Batch 2

Analytics includes robust summaries, method-specific relationship matrices, category associations, a missingness workbench and read-only sensitivity comparisons. Insights highlight sensitivity, substantial differences between mean and median, overlapping gaps and possible linear redundancy. Clean and Transform previews show measured changes for bounded datasets. All simulations are advisory. A user still chooses a treatment and approves a separate candidate.

## Refyn Next Batch 3

Clean offers Fill by group under Missing values. Category mapping can propose similar labels for individual approval and correction. Transform > Features produces new columns from structured choices. Every change requires a preview and explicit approval. Data Quality includes custom checks that can be downloaded as JSON and run against another active version with matching column names. The structural score is independent of those checks. Explorer's Inspect action brings together the distribution, semantic evidence, readiness by use and links into preparation. No general model-readiness grade is assigned.

## Refyn Next Batch 4

Pipelines starts with the selected dataset's active history. Add or reorder steps, edit settings, disable or remove operations and inspect the downstream lineage. To restore a project, first import the source dataset. Then load the project in Pipelines, review column bindings and assess compatibility. Confirm the preview and review the statistical evidence before applying. The entire pipeline rebuilds from the immutable original and commits as one undoable version. A draft lives only in the current editor. Download an edited recipe before navigating away.

Export offers a recipe, a project containing historical evidence, a readable Python script and a notebook alongside the verified replay bundle, data and quality report. Projects omit source rows. Names, category mappings, fitted labels, rules and replacement parameters can still contain sensitive information.

## Refyn Next Batch 5A

The single-dataset rule above describes the MVP. The temporary workspace now holds up to eight datasets. Open Datasets in the workspace header to switch, rename, add, replace, remove or combine datasets. Display names leave source filenames intact. The active choice is shared across tabs. Save draft recipes before switching. Switching clears transformation previews. Each dataset keeps its committed pipeline, profile, quality results and undo/redo history.

From Home, preview the next import and choose Add as another dataset or explicitly approve replacement. Replacement affects only the selected dataset after successful publication. Removal needs a separate confirmation. Removing or replacing a dataset discards its history permanently. Existing derived snapshots stay usable.

To combine data, select the left dataset, the second dataset and an operation. Map key pairs or all append columns, review the dimensions and warnings, then choose Create dataset. The result starts with its own immutable V01. Return to the sources by switching datasets. To discard the result, remove it from Datasets. Undo within a result only covers changes after V01.

Recipes and projects record the required derived input. Recreate or supply the combined snapshot separately before running downstream steps. The original relation cannot be replayed from a single uploaded file. Pandas scripts, notebooks and exact replay are disabled for derived datasets. Data, history and report exports remain available. Lineage references are identifiers and mappings, with no embedded source rows.

## Refyn Next Batch 5B

Open SQL in the local workspace after importing data. The browser shows every owned dataset at its current version, including joined and appended snapshots. Pick an example or insert table and column names at the cursor. Run with Ctrl+Enter or Command+Enter. Cancel stops the current worker. Schema warnings explain how Refyn represents the data in DuckDB.

Use one analytical SELECT with filters, DISTINCT, grouping, HAVING, ordering, limits, inner or outer joins, nonrecursive CTEs, subqueries, CASE and supported aggregate or window functions. Table functions, arbitrary functions and administrative SQL are unavailable. For example, choose Count by first column to see a query using your own table. Use ORDER BY with a unique tie breaker for repeatable row order.

The ten most recent distinct successful queries are available within the temporary session. Query text may include private literals. End the workspace to clear it. History reuses the text against current versions. If you re-import data, update the generated table names. Keep the SQL text, DuckDB version, version IDs and source inputs separately if the analysis must be reproduced. SQL does not change datasets, add pipeline steps, create derived datasets or participate in recipe, Pandas or exact replay downloads.

Download CSV exports the displayed result only. A warning indicates truncation. SQL results use text to preserve digits across the browser boundary, including integers larger than JavaScript can represent exactly. Spreadsheet protections apply to all displayed values and headers, including numeric-looking text with a leading minus or plus. NULL and empty string become empty CSV fields. The CSV cannot recover all original types. No SQL execution is available in the hosted demo.

## Batch 5C

ML Readiness screens the active version for classification or regression. Select a target and features, then identify any entity, time or group columns. Review prioritized evidence before choosing a split. Fit preprocessing only on training rows so held-out values cannot influence learned parameters. Links open Clean, Transform and Analytics. No split, transformation or training runs automatically.

Dataset Comparison compares retained versions of two independent imports. Check the exact-name suggestions and map renamed columns explicitly. Unmapped fields count as removed or added. Optional unique keys identify added and removed rows and edits to mapped values. Both workspaces download versioned JSON reports which can contain sensitive labels.
