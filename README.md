# Refyn
Intelligent Data Preparation & Analytics Studio

Refyn is a no-code workspace for importing, profiling, cleaning, transforming, analyzing and exporting tabular datasets. Its core principles are user control, explainability, reversibility and reproducibility.

**Refyn Next release candidate.** Workspaces support temporary CSV, XLSX and JSON imports, profiling, quality assessments, advisory recommendations, and reviewed cleaning and structural transformations.

## Local and hosted scope

Both profiles support multiple datasets, joins, pipelines, statistical previews, structural quality checks, ML readiness and dataset comparison. Local mode also provides read-only DuckDB SQL. Hosted mode omits the SQL page and API. Hosted quotas are smaller. Sessions and files are temporary. A cold start, restart or deployment can erase work. Download results before leaving.

Pandas scripts and notebooks are approximate translations for supported operations only. Unsupported steps can block the entire download. For eligible single-source histories, keep the original file and exact replay bundle. Joined and appended datasets cannot replay the source combination. Export the resulting data separately.

Local benchmarks describe particular fixtures and machines. They do not establish hosted capacity. See [deployment checks](docs/DEPLOYMENT.md) before upgrading the demo.

## Stack
React, TypeScript, Vite, Tailwind CSS, FastAPI, Python, Pandas, NumPy and Plotly.js. Temporary session storage, no compulsory login or paid API.

## Documentation
- [Coding agent instructions](AGENTS.md)
- [Product scope](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Design system](docs/DESIGN_SYSTEM.md)
- [Quality methodology](docs/DATA_QUALITY.md)
- [API baseline](docs/API_SPEC.md)
- [Roadmap](docs/ROADMAP.md)
- [Testing and CI](docs/TESTING.md)
- [Release checklist and proposed v1.0.0 summary](docs/RELEASE_CHECKLIST.md)

## Getting started on Windows

Run the backend and frontend in separate PowerShell terminals from the repository root. Use Python 3.13 and Node.js 26.14.0. Windows x64 was also verified on Python 3.15.2, with npm 11.21.3 for the frontend.

Before installing dependencies, run this block in each PowerShell terminal. The settings apply to that terminal and its child processes.

```powershell
# Run from the checkout root.
$refynRuntime = Join-Path (Get-Location).Path 'runtime'
$env:TEMP = Join-Path $refynRuntime 'tmp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = Join-Path $refynRuntime 'pip-cache'
$env:npm_config_cache = Join-Path $refynRuntime 'npm-cache'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
```

### Backend

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --no-deps -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Calling the virtual environment's Python directly avoids changing PowerShell's script execution policy. FastAPI serves interactive API documentation at http://127.0.0.1:8000/docs.

### Frontend

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open http://127.0.0.1:5173 and look for **Workspace connected** in the Home footer. Browse or drop a CSV, XLSX or JSON file, or choose a synthetic sample. Request a preview, check the settings and rows, and select **Confirm import**. For Excel, select **Read worksheets**, choose a worksheet and update the preview first. Overview shows the filename, version, dimensions, missing and duplicate counts, and per-column summaries. Select **Import another dataset** to test replacement. **Cancel import** preserves the active dataset. Vite proxies /api/v1 to the backend. The default setup needs no environment file. For a custom backend origin, copy frontend/.env.example to frontend/.env.local, set REFYN_BACKEND_URL to that origin and restart Vite.

Verify both URLs return a status of ok.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health
```

### Verify the temporary workspace

Import a dataset and confirm that Overview shows its filename and **V01** in the sidebar. Refresh the page in the same browser to recover the workspace. A separate browser profile starts empty. Previewing a replacement leaves the current dataset available until confirmation. In the sidebar, **End workspace** asks before deleting the temporary source, datasets, versions and previews. Canceling that dialog keeps them available.

The defaults are 15 minutes for a preview, 2 hours of session inactivity, and 24 hours total for a session. Reading the workspace or checking backend health does not reset the idle timer. A backend restart ends all sessions and cleans the previous runtime directories. For a short local expiry check, set `$env:REFYN_SESSION_IDLE_SECONDS = '15'` in the backend PowerShell before starting it, import a small sample, then wait 15 seconds after confirmation and refresh. Remove that process setting with `Remove-Item Env:REFYN_SESSION_IDLE_SECONDS` when done.

For a manual UI check, stop the backend with Ctrl+C and reload Home. The footer should show **Connection unavailable**. Restart the backend and click **Retry connection** to verify recovery.

After moving a checkout, recreate the Python virtual environment in the new location and rerun npm ci. The virtual environment records absolute paths when it is created.

### Verify profiling and Data Explorer

Confirm one of the synthetic samples. In Overview, compare the row count to the import preview and inspect the column summary. Click a column name to open its inspector. In Data Explorer, select 25, 50, or 100 rows per page, change the page, and click a column heading to cycle ascending, descending, and source order. Search spans all columns. Apply a filter by selecting a column and operator, and use **Visible columns** to change the projection. Inspect a numerical column for sample variance and a histogram, or a categorical column for top-value counts. Refresh or return to Overview to verify the dataset and version are unchanged.

Missing counts include explicit nulls and absent JSON fields. Empty and whitespace-only strings and literal tokens such as NA stay in the dataset. The inspector reports missing-like text separately.

### Local checks

From the frontend directory, run these commands.

```powershell
npm.cmd run lint
npm.cmd test
npm.cmd run build
```

From the backend directory, run these commands.

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m ruff check --no-cache .
.\.venv\Scripts\python.exe -m pytest
```

The npm lockfile and backend/requirements.txt pin runtime dependencies, including transitives. The backend/requirements-dev.txt lock includes the runtime lock and adds test and lint tools. The backend .in files are inputs for deliberate dependency updates. The production frontend expects its host to serve the API at the same origin under /api/v1 and fall back to index.html for frontend routes, including direct visits to /workspace/analytics.

## License

Refyn is available under the [MIT License](LICENSE).

### Milestone 06 · Data Quality

Import a built-in synthetic sample and use the score summary on Overview to open Data Quality. Customer records is reproducible JSON with distinct null and absent fields, mixed representations and eligible native numerical values. Retail sales and Housing prices are CSV with empty fields preserved as text. Inspect dimension weights and rule details, filter findings by priority, open evidence, and use View in Data Explorer to see the exact affected rows. Clear the issue filter to return to the full view. Switch between IQR and Z-score under Potential outliers and expand recommendations to see trade-offs. These actions are version-bound reads. Compare the version shown in the sidebar before and after reviewing a finding.

Quality measures documented structural rules. CSV empty strings and tokens such as NA remain stored text and are reported separately from missing cells. Outliers and heuristic review findings carry no score penalty. See [scoring rules and worked examples](docs/DATA_QUALITY.md), [API contracts](docs/API_SPEC.md), and [cache design](docs/ARCHITECTURE.md). Use the PowerShell verification commands above for the backend and frontend suites.

### Verify a column rename

Import Retail sales and confirm V01. Open Transform, select Rename column, choose unit_price and enter price_per_unit. Generate a preview and verify that the comparison reports one renamed column and zero modified cells. Discard it and check that V01 remains active. Generate the preview again and select Apply operation. The sidebar should show V02. Check the updated label in Overview, Data Explorer and Data Quality. The original version and source remain preserved. Reusing or applying an expired preview requires a fresh review.

See the [transformation API](docs/API_SPEC.md) and [architecture](docs/ARCHITECTURE.md) for the candidate lifetime, storage limits and operation history metadata. The same import, profile and quality workflows remain available for CSV, XLSX and JSON.

### Verify cleaning

Import Customer records and open Clean. Select Missing values, Fill missing values, annual_spend and Median. Generate a preview, inspect the two changed values, then discard and verify V01. Generate again and apply. V02 has the two spend gaps filled and retains the unrelated postal-code null. Use Browse stored categories to configure an explicit mapping. The Retail sales and Housing prices samples expose numerical outliers for inspection and explicit treatment. The full [operation parameters](docs/API_SPEC.md) and [cleaning conventions](docs/DATA_QUALITY.md) describe each option.

## Transformation Workspace

Transform can rename, drop, select and reorder columns, filter rows using multiple conditions, and sort rows by multiple keys. Choose a configuration, select **Generate preview**, and inspect the evidence before selecting **Apply operation**. Discard leaves the active version unchanged. Applying updates Overview, Data Explorer and Data Quality and adds one immutable version. Explorer's view controls leave the committed dataset unchanged.

For a local acceptance check, import **Retail sales**, select **Transform → Rows → Filter rows**, choose **Keep matching rows**, and configure **quantity** greater than or equal to **2** and **region** containing **north**. Select **All conditions (AND)**. Check that the preview gives matching, removed and remaining counts. Discard it and confirm the version is still V01. Generate again, apply, and check that V02 appears with the reduced row count in Overview and Data Explorer. See the [API contract](docs/API_SPEC.md) and [workspace design](docs/DESIGN_SYSTEM.md).

## History and comparison

Use the topbar Undo and Redo buttons to move between saved snapshots. History opens with the newest version first. Select an entry to read its operation details or inspect its rows. Compare versions defaults to the original and active snapshots. The quality section reports the score in each version, the difference in percentage points and changes in applicable checks or coverage.

For a local check, import **Retail sales**, rename a column, then undo. Generate and discard another preview and confirm Redo is still available. Generate a fresh preview and approve removal of the redoable version before applying. Open **History → Preview restoration**, inspect the changes and apply. The restored version should have a new number and the original columns. Undo to return to your previous transformation.

## Analytics Workspace

Open **Analytics** on an imported dataset to view statistics, distributions, relationships, time series and advisory insights for the active version. Analytics reads confirmed snapshots. It creates no versions. Plotly renders the charts locally in the browser and loads only on chart views.

For a local check, import **Retail sales**. In **Distributions**, choose **quantity** and 12 bins. The histogram accounts for 241 eligible values, and the box plot flags one potential extreme. In **Relationships**, choose **quantity** and **unit_price** to see 240 complete pairs. In **Time series**, group **order_date** monthly and use **Sum** with **quantity**. After applying a cleaning operation, use Undo and Redo and confirm Analytics follows the active version. See the [API contract](docs/API_SPEC.md) and [statistical conventions](docs/DATA_QUALITY.md).

## Export and reports

Open **Export** from the top bar. Choose the active version or a retained historical version. Download CSV, Excel or JSON with the available options. The HTML quality report opens locally and supports the browser's Print to PDF command. History and replay artifacts can contain user-entered parameters.

To reproduce the selected dataset, extract the Python ZIP. From its directory with Python 3.15, run:

```powershell
python -m pip install -r requirements.txt
python replay.py 'D:\path\to\original.csv' 'D:\path\to\reconstructed.jsonl'
```

Use the exact original file bytes. The script verifies the input and reconstructed snapshot fingerprints before publishing a new output file. The tagged JSON Lines output preserves committed values, identifiers and order. Selected logical metadata is in workflow.json. Keep the bundle private if operations contain sensitive parameters.

Import Retail sales, rename a column, then select the original version from Export and download CSV. Its header should use the original name while the workspace remains on the renamed version. [Export API](docs/API_SPEC.md)

## Refyn Next development branch

Batch 1 adds type suggestions and parse coverage in import preview, Overview and the column inspector. In Clean, review the numeric locale or date order before conversion. To exclude a placeholder without rewriting it, open the column inspector, choose **Edit analytical missingness policy**, enter one exact token per line, generate a preview and apply. Undo restores the previous policy. See [data conventions](docs/DATA_QUALITY.md#batch-1-intelligent-data-foundation) and [verification](docs/TESTING.md#batch-1-local-verification). These changes are local to development.

## Statistical intelligence and decision analysis

Import the synthetic Housing prices sample and open **Analytics / Sensitivity**. Select floor_area_m2 and sale_price. Compare Pearson, Spearman and Kendall before and after excluding flags. One extreme price strongly changes Pearson. The original remains active until you explicitly preview and apply a cleaning operation. **Missingness** compares physical gaps and policy exclusions, while **Relationships** includes rank matrices and category effect sizes.

See [statistical conventions](docs/DATA_QUALITY.md#batch-2-statistical-conventions) and [local measurements](docs/TESTING.md#batch-2-verification).
