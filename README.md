# Refyn
Intelligent Data Preparation & Analytics Studio

Refyn is a planned no-code workspace for importing, profiling, cleaning, transforming, analyzing and exporting tabular datasets. Its core principles are user control, explainability, reversibility and reproducibility.

**Status: Milestone 05 adds read-only dataset profiles and Data Explorer to temporary CSV, XLSX, JSON and sample workspaces.** Quality scoring and dataset mutations remain planned.

## Planned stack
React, TypeScript, Vite, Tailwind CSS, FastAPI, Python, Pandas, NumPy, SciPy and Plotly.js. Temporary session storage, no compulsory login or paid API.

## Documentation
- [Coding agent instructions](AGENTS.md)
- [Product scope](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Design system](docs/DESIGN_SYSTEM.md)
- [Quality methodology](docs/DATA_QUALITY.md)
- [API baseline](docs/API_SPEC.md)
- [Roadmap](docs/ROADMAP.md)

## Getting started on Windows

Run the backend and frontend in separate PowerShell terminals from the repository root. The local toolchain is Python 3.15.2 (Windows x64), Node.js 26.14.0 and npm 11.21.3.

Before installing dependencies, run this block in each PowerShell terminal. The settings apply to that terminal and its child processes.

```powershell
Set-Location D:\Refyn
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
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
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

The npm lockfile and backend/requirements-dev.txt pin direct and transitive dependencies. The backend .in files list direct requirements for future updates. The production frontend expects its host to serve the API at the same origin under /api/v1 and fall back to index.html for frontend routes, including direct visits to /workspace/analytics.

## License

Refyn is available under the [MIT License](LICENSE).
