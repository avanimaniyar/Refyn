<div align="center">

# Refyn
**Data preparation & analytics studio**

[Open the live demo](https://refyn-pr4m.onrender.com/) · [Try a sample](docs/WALKTHROUGH.md) · [Architecture](docs/ARCHITECTURE.md) · [Release notes](docs/releases/v1.0.0.md)

[![CI](https://github.com/avanimaniyar/Refyn/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/avanimaniyar/Refyn/actions/workflows/ci.yml)
![React](https://img.shields.io/badge/React-19-503941)
![FastAPI](https://img.shields.io/badge/Python-FastAPI-426660)
![DuckDB](https://img.shields.io/badge/DuckDB-local_SQL-584E45)

</div>

Refyn lets analysts see how a cleaning decision changes their conclusions before they change the data. Import a table, investigate a finding and compare a proposed edit with the active version. Apply it to create a new snapshot or discard it and keep exploring.

## How much can one sale change a correlation?

Open **Housing prices → Analytics → Sensitivity** and choose `floor_area_m2` and `sale_price`. The synthetic sample contains one extreme sale. The rank measures show a strong relationship even when the linear correlation looks weak.

![Housing sensitivity with observed and simulated correlations](docs/assets/housing.png)

| Live calculation at 3a57493 | Complete pairs | Pearson r | Spearman ρ | Kendall τ-b |
| --- | ---: | ---: | ---: | ---: |
| All observations | 221 | 0.300424 | 0.908910 | 0.746308 |
| Exclude the IQR flag in simulation | 220 | 0.908632 | 0.915974 | 0.753800 |

Z-score and modified Z-score flagged the same pair here. The difference is a reason to investigate that sale. It does not establish that the value is wrong. The simulation leaves the imported version intact.

## From a finding to a decision

| Workspace | What you can verify |
| --- | --- |
| Import & explore | Preview CSV, XLSX or JSON. Inspect parse coverage, distinct values and row-level evidence. Keep absent fields, nulls and literal text distinct. |
| Quality & cleaning | Trace a score to its structural rules. Review missing values, duplicates, outliers and type conversions. Recommendations never apply edits. |
| Transform & combine | Preview derived columns and reshaping. Check join cardinality before creating a separate result. Save ordered steps and check compatibility on another input. |
| Analytics & comparison | Inspect distributions, associations and sensitivity. Match snapshots by key and compare both individual records and distributions. |
| ML readiness | Select a target and features, then review missing labels, imbalance and potential leakage before training elsewhere. |

### Review the statistical cost of a fill

In this synthetic February table, median imputation removes **11 gaps** in spend. The candidate also reduces sample variance. Refyn shows both effects before approval.

![Median fill with expanded statistical impact and a variance warning](docs/assets/impact.png)

<details>
<summary><strong>Explore five more workspaces</strong> · synthetic data, local desktop captures</summary>

#### Structural quality and issue evidence
![Quality dimensions and missing-value findings](docs/assets/data-quality.png)

#### Ordered pipeline steps and input bindings
![Pipeline editor with a rename step](docs/assets/pipelines.png)

#### Potential target leakage
![ML readiness flags a feature that copies the target](docs/assets/readiness.png)

#### Distribution drift
![Shared spend bins for two monthly datasets](docs/assets/drift.png)

#### Read-only SQL · local installation only
![Local DuckDB query and returned rows](docs/assets/query.png)

</details>

## Architecture

```mermaid
flowchart LR
  UI[React + TypeScript] -->|Same-origin API| API[FastAPI]
  API --> S[Session and quota checks]
  S --> V[(Temporary version store)]
  S --> A[Profiling and statistics]
  S --> T[Transformation registry]
  S -. Local only .-> Q[DuckDB worker]
  V --> A
  V --> T
```

The client uses Vite, Tailwind CSS, Radix UI and Plotly.js. Python services use Pandas and NumPy. Statistical tests cross-check selected results against SciPy. Stable row and column identities let the comparison service distinguish changed cells from removed rows.

### How a change becomes a version

```mermaid
flowchart LR
  F[File] --> I[Import preview] -->|Confirm| B[Immutable snapshot]
  B --> C[Temporary candidate]
  C --> D[Compare values and statistics]
  D -->|Discard| X[Remove candidate]
  D -->|Approve| G{Base current and candidate valid?}
  G -->|Yes| N[Publish one new version]
  G -->|No| R[Reject and regenerate]
  N --> E[Export data and history]
```

## Hosted and local use

| | Hosted demo | Local |
| --- | --- | --- |
| Imports, joins, pipelines, assessments and exports | Available within hosted limits | Available |
| DuckDB SQL | Page and API disabled | Read-only queries |
| Storage | Temporary, 5 MiB upload limit by default | Temporary, configurable limits |

Use synthetic data on the demo. Files go to the server. Anonymous session cookies scope access, and version checks reject stale writes. Cold starts, limited concurrent workspaces, expiry and restarts can interrupt a session. Download results before leaving and end the workspace to release its storage.

Keep the original file with the exact replay bundle for eligible single-source histories. Export joined or appended results separately. Generated Pandas scripts and notebooks approximate supported operations and may be unavailable for an unsupported history. Structural scores cannot establish real-world accuracy.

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


## Verification

Run these from the checkout root after installation.

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m ruff check --no-cache .
.\.venv\Scripts\python.exe -m pytest
Pop-Location
Push-Location frontend
npm.cmd run lint
npm.cmd test
npm.cmd run build
Pop-Location
```

The [recorded Windows verification](docs/RELEASE_CHECKLIST.md) passed 326 backend and 81 frontend tests. The Plotly bundle still triggers a size warning. See [test fixtures and measurements](docs/TESTING.md) for methodology.

| Local Windows FastAPI TestClient observation | Review | Creation |
| --- | ---: | ---: |
| Inner join of two 5,000-row inputs → 5,000 rows | 1,310 ms | 967 ms |
| Append the same inputs → 10,000 rows | 320 ms | 486 ms |

Creation replans the operation independently. These are single local observations. Hosted latency and capacity remain workload-dependent.

[API](docs/API_SPEC.md) · [Statistical conventions](docs/DATA_QUALITY.md) · [Deployment](docs/DEPLOYMENT.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
