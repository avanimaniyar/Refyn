# Refyn
Intelligent Data Preparation & Analytics Studio

Refyn is a planned no-code workspace for importing, profiling, cleaning, transforming, analyzing and exporting tabular datasets. Its core principles are user control, explainability, reversibility and reproducibility.

**Status: Milestone 03 adds temporary ingestion for CSV, XLSX, JSON and three synthetic samples.** Profiling and later dataset operations remain planned.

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

Open http://127.0.0.1:5173 and look for **Workspace connected** in the Home footer. Browse or drop a CSV, XLSX or JSON file, or choose a synthetic sample. Request a preview, check the settings and rows, and select **Confirm import**. For Excel, select **Read worksheets**, choose a worksheet and update the preview first. Overview shows the filename and actual dimensions. Select **Import another dataset** to test replacement. **Cancel import** preserves the active dataset. Vite proxies /api/v1 to the backend. The default setup needs no environment file. For a custom backend origin, copy frontend/.env.example to frontend/.env.local, set REFYN_BACKEND_URL to that origin and restart Vite.

Verify both URLs return a status of ok.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health
```

For a manual UI check, stop the backend with Ctrl+C and reload Home. The footer should show **Connection unavailable**. Restart the backend and click **Retry connection** to verify recovery.

After moving a checkout, recreate the Python virtual environment in the new location and rerun npm ci. The virtual environment records absolute paths when it is created.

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
