# Refyn testing and local performance

Milestone 13C verifies the application locally with small deterministic fixtures, the existing synthetic samples and bounded two-workspace benchmarks.

## Run the checks

From the repository root in PowerShell, use the existing Python environment or the isolated Windows x64 Python 3.13 environment described below. The application test suites use pytest and FastAPI TestClient for server behavior, and Vitest with Testing Library for the React UI.

```powershell
$env:TEMP = 'D:\Refyn\runtime\tmp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = 'D:\Refyn\runtime\pip-cache'
$env:npm_config_cache = 'D:\Refyn\runtime\npm-cache'
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q
.\backend\.venv\Scripts\python.exe -m ruff check backend scripts/benchmark.py
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
```

The full backend suite passed 170 tests on each of CPython 3.13.11 and 3.15.2. The frontend suite passed 63 tests across 10 files. Lint and the production build passed. The build emitted the existing lazy Plotly chunk-size warning.

### Acceptance layers

- `backend/tests/test_acceptance.py` runs the full API lifecycle for semicolon-delimited CSV, a selected Excel sheet and JSON containing explicit null. It covers import options and preview, profiling, quality and recommendations, discarded and applied cleaning, rename and sort, Undo and Redo, branch-drop approval, historical inspection and comparison, stale and current Analytics, CSV/XLSX/JSON exports and standalone HTML, branch and restore replay, Undo after restore, and workspace teardown. Replay outputs are compared byte-for-byte against the selected stored versions.
- The browser script uses Chrome DevTools Protocol, Node's built-in WebSocket and an isolated Chrome profile. It covers keyboard focus, privacy dialog entry and Escape with focus return, sample import and quality, a recommendation link into Clean, disabled incomplete configuration, discard and apply, version refresh in Analytics after Undo and Redo, a real HTML report response, and cancel/confirm of workspace termination. The verified viewports were 1366×768 with Retail sales and 390×844 with Customer records. API acceptance handles the complete Excel and replay scenarios.
- Existing domain tests cover detailed statistics, scoring, storage codecs and operation schemas. Existing UI tests cover state and retry behavior, including late responses and loading states. Browser acceptance checks rendered controls and state transitions on live servers.

Use an isolated backend and frontend for browser acceptance. In separate terminals from the repository root:

```powershell
# Backend
$env:PYTHONPATH = 'D:\Refyn\backend'
.\backend\.venv\Scripts\python.exe -c "from pathlib import Path; import uvicorn; from app.main import create_app; uvicorn.run(create_app(Path('runtime/milestone-13c/browser-store')), host='127.0.0.1', port=8015)"
# Frontend
$env:REFYN_BACKEND_URL = 'http://127.0.0.1:8015'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5185 --strictPort
# Verification
node scripts/browser-acceptance.mjs
```

The final command prints a success message and writes screenshots and `browser-results.json` in `runtime/milestone-13c`. Set `REFYN_CHROME` to override the Chrome executable, `REFYN_ACCEPTANCE_URL` to select another isolated localhost origin, and `REFYN_ACCEPTANCE_OUTPUT` or `REFYN_CHROME_DEBUG_PORT` when running with a different profile or port.

## Concurrency, failure and limits

- Two independent cookie jars imported concurrently against one real application lifespan. Cross-workspace analytics returned 404. An analytics request and a CSV export held the two shared read slots, and another read returned `429 READ_BUSY`. Ending the analytics owner's workspace while its request was in flight caused that request to return 401 at the final owner check. The other workspace's export returned the original rows and could still profile afterward.
- Existing regression tests verify duplicate confirmation and apply, conflicting and stale history requests, preview replacement and expiry, operation and manifest publication failure, preservation of original bytes, abandoned branch deletion and delayed deletion during a live writer. Temporary and retired paths remain accounted for until cleanup succeeds.
- Ingest tests lower limits and verify 413 with `UPLOAD_LIMIT`, `WORKBOOK_LIMIT`, `DATASET_LIMIT` or `SNAPSHOT_LIMIT`. Quota tests cover `SESSION_STORAGE_LIMIT`, `APP_STORAGE_LIMIT`, `VERSION_LIMIT`, `SESSION_LIMIT` and `PREVIEW_LIMIT`, with accounting and retained-state assertions. Export tests cover bounded buffers and workbook size; these avoid allocating a production-size oversized artifact.
- Replay verifies the source, reconstructed V01, selected result and logical schema before writing output. It flushes and syncs a temporary file beside the destination, then atomically creates the destination via a hard link. The destination cannot replace an existing file. Regression tests cover a failure after writing partial bytes, link failure, temporary-file cleanup, existing destination preservation and retry. The filesystem must support hard links, such as NTFS or a typical Linux filesystem. The implementation does not guarantee cleanup after a forced process kill or full crash durability.

## Python compatibility

CPython 3.13.11 x64 was provisioned from the official `python` NuGet package at version 3.13.11 under `runtime/milestone-13c/python313`. The original 3.15 environment was kept. A fresh venv installed the existing development pins using wheels only, and `pip check` passed. One parser exception clause needed parentheses for 3.13 syntax. Ruff now targets 3.13 to guard the source baseline. The live 3.13 server passed the health check and browser verification. The complete backend suite exercised ingestion, statistics, exports and generated replay subprocesses on both runtimes. A 3.15-generated CSV branch bundle also ran under 3.13 and produced the same SHA-256 and bytes as the 3.15 output.

```powershell
$root = 'D:\Refyn\runtime\milestone-13c'
New-Item -ItemType Directory -Force $root | Out-Null
$uri = 'https://api.nuget.org/v3-flatcontainer/python/3.13.11/python.3.13.11.nupkg'
Invoke-WebRequest $uri -OutFile "$root\python-3.13.11.zip"
Expand-Archive "$root\python-3.13.11.zip" -DestinationPath "$root\python313"
& "$root\python313\tools\python.exe" -m venv "$root\venv313"
& "$root\venv313\Scripts\python.exe" -m pip install --only-binary=:all: -r backend/requirements-dev.txt
& "$root\venv313\Scripts\python.exe" -m pip check
& "$root\venv313\Scripts\python.exe" -m pytest backend/tests -q
```

The Windows x64 result supports Python 3.13 as the preferred candidate for a production runtime. Linux host execution, 3.14 execution and clean install against a production lock remain open. Use the current patched 3.13 release when validating the intended host.

## Performance and storage lock

`scripts/benchmark.py` uses the actual ASGI app in one Python process, with local filesystem storage and distinct workspaces. It generates deterministic CSV with a categorical region and seven integer columns. Each run creates a new store and imports the same fixture into both workspaces. Cold and cached profile/quality requests are timed separately. The benchmark then times cleaning preview/apply, filter and sort previews, correlation, bounded scatter, dataset exports and the HTML report. The mixed batch starts correlation, a CSV export and a reviewed rename apply together. Timings include ASGI routing and serialization, while local TestClient omits HTTP sockets and transport backpressure. The test-only lock wrapper measures outer acquisitions, excluding counted reentrant acquisitions. Peak process memory is Windows peak working set, sampled after the run and cumulative within a benchmark process. Accounted storage excludes the OS, interpreter, npm assets and unrelated local files.

```powershell
$env:PYTHONPATH = 'D:\Refyn\backend'
$py = '.\runtime\milestone-13c\venv313\Scripts\python.exe'
& $py scripts/benchmark.py --rows 10000 --runs 3 --output runtime/milestone-13c/benchmark-10000.json
& $py scripts/benchmark.py --rows 40000 --runs 1 --output runtime/milestone-13c/benchmark-40000.json
```

Windows 11, Intel Core i3-1125G4 with 8 logical CPUs, CPython 3.13.11. The time columns show the median of three runs at 10,000 rows and the single recorded run at 40,000 rows. Times are in milliseconds.

| Operation | 10,000 × 8, 3 runs | 40,000 × 8, 1 run |
| --- | ---: | ---: |
| Import preview / confirm, first workspace | 893 / 8.5 | 1,636 / 6.3 |
| Profile, cold / cached | 553 / 3.8 | 1,501 / 3.4 |
| Quality, cold / cached | 441 / 3.6 | 1,494 / 3.4 |
| Cleaning preview / apply | 356 / 23 | 1,194 / 25 |
| Filter / sort preview | 320 / 363 | 887 / 1,148 |
| Pearson correlation, 7 columns | 370 | 899 |
| Scatter, 1,000 displayed points | 200 | 533 |
| CSV / JSON export | 190 / 664 | 561 / 1,413 |
| XLSX / HTML report | 2,655 / 2,223 | 413 EXPORT_LIMIT / 5,558 |
| Mixed batch correlation / export / apply | 484 / 468 / 441 | 1,346 / 1,322 / 1,324 |

Peak process working sets were 135.8 MiB and 172.7 MiB. The synthetic CSV inputs were 321,447 bytes and 1,285,690 bytes per workspace. With two workspaces and their committed versions, managed storage was approximately 3.95 MiB and 15.76 MiB before termination, respectively. It returned to zero accounted bytes each time. The only recorded error was expected: `413 EXPORT_LIMIT` for the 40,000-row XLSX export, which exceeds the workbook cell cap. The mixed batch had three successful responses in all four runs.

The three 10,000-row mixed batches had maximum outer lock waits of 134–487 ms and maximum holds of 102–350 ms. The 40,000-row batch had a 1,075 ms maximum wait and a 763 ms maximum hold. In isolation on the larger fixture, correlation and scatter held the lock for a maximum of 362 ms and 332 ms, respectively. This demonstrates a delay for otherwise independent workspace work. Snapshot reads and retired-file cleanup currently rely on the same lock, and a version-level reader lifetime mechanism would need its own design and tests. No locking change was made in this phase.

## Public demonstration prerequisites

Use one worker and one process with private writable ephemeral storage. For a small starting trial, budget 1 GiB RAM, at least one vCPU and 1 GiB of free temporary disk. Start with two concurrent workspaces and roughly 10,000 rows and 100,000 cells per dataset until the intended host is measured. Start with the current two read slots and one profiling slot, reduce public admission and input limits to a measured fixture envelope, and keep rate, connection and upload time limits at the ingress. Budget separate space for managed storage, transient files and the application. Serve the frontend and API on one HTTPS origin, require Secure cookies, and configure logs and health checks for the selected host. Measure real requests, cold starts, simultaneous users, slow downloads and disk headroom on that host before selecting a tier or publishing. The benchmark is a local observation, not a capacity guarantee.

Regression logs, benchmark JSON, browser screenshots and results are in `runtime/milestone-13c`. Synthetic inputs, the local interpreter and all outputs stay outside Git.

## Milestone 13D CI and clean installs

The backend workflow checks Ubuntu 24.04 on Python 3.13 and 3.15. It installs the development lock, which includes the production lock at `backend/requirements.txt`, then runs `pip check`, Ruff and the full pytest suite. API acceptance and replay fingerprint checks run as part of that suite. The frontend job uses Node.js 26.14.0, `npm ci`, ESLint, Vitest and the production build. Both jobs run on pull requests and pushes to main, with dependency download caching and read-only repository permissions.

From a new backend environment at the checkout root:

```powershell
python -m pip install --only-binary=:all: --no-deps -r backend/requirements-dev.txt
python -m pip check
python -m ruff check --no-cache backend scripts/benchmark.py
python -m pytest backend/tests -q
npm --prefix frontend ci
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

For application-only execution, use `backend/requirements.txt`. The generated replay lock pins only its required parsing and transformation packages and their transitives. Update the runtime and replay pin sets together when changing dependencies.

The clean Windows verification used a Git archive with the release changes overlaid, fresh environments and no operator fonts. GitHub-hosted and Linux runtime results await the first workflow run. [Release checklist](RELEASE_CHECKLIST.md)

The Windows runs passed **171 backend tests on each Python version** and **63 frontend tests**. Clean installs passed `pip check`. Ruff, ESLint, the production build, and actionlint 1.7.12 passed. A production-only Python 3.13 server imported Retail sales, published V02 after a column rename and exported CSV and an HTML quality report. A separate replay environment installed the 12 pinned bundle dependencies and matched the stored V02 SHA-256. A retry preserved the existing output. Chrome rendered the production Analytics deep link with Segoe UI for workspace text and the bundled Instrument Serif wordmark, with no external HTTP requests. The Milestone 13D build warned about unresolved operator fonts and the lazy Plotly chunk. Milestone 14E conditionally declares locally provisioned operator fonts. Verification evidence is under `runtime/milestone-13d`.

## Milestone 14D live verification

Chrome and HTTP checks ran sequentially against Render at the reported deployed revision `b8c9bb8` using only synthetic data. They covered all workspace routes, three samples, CSV/XLSX/JSON uploads, transformation and history, chart and insight rendering, exports, account-free session isolation and mutation protection. All test workspaces were ended. Browser coverage included 1366 × 768 and 390 × 844. The live browser logged 404s for the favicon and optional operator fonts. No uncaught JavaScript exceptions or live 5xx responses were observed in the exercised flows.

The replay bundle downloaded from Render ran separately on Windows with the existing pinned environment. It matched the selected snapshot fingerprint and refused to overwrite the output. The live timing and GitHub runner memory figures are individual observations. They do not establish Render capacity or represent the preceding local benchmarks. The GitHub container peak was **137,981,952 bytes** under the 512 MiB cap. [Deployment verification results](DEPLOYMENT.md#container-and-live-verification-results)

## Batch 1 local verification

Run the standard checks at the start of this document. The development lock adds Hypothesis and SciPy for generated parsing cases and independent statistical comparisons. They are excluded from runtime and downloaded replay requirements.

From D:\Refyn in PowerShell, reproduce the three synthetic sizes with the existing benchmark harness.

```powershell
$env:PYTHONPATH = 'D:\Refyn\backend'
foreach ($n in 1000,10000,40000) {
  .\backend\.venv\Scripts\python.exe scripts/benchmark.py --rows $n --runs 1 --output "runtime/batch1/final-$n.json"
}
```

Local Windows 11, Python 3.15.2, eight columns, one measured run per size during regression testing. Times in milliseconds for import preview, cold reads and uppercase cleaning of region. Peak working set includes the interpreter. These are observations under shared load, without a capacity claim.

| Rows | Import | Profile | Quality | Clean preview | Apply | Peak MiB |
|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | 113 | 85 | 57 | 37 | 21 | 122 |
| 10,000 | 893 | 411 | 354 | 306 | 23 | 154 |
| 40,000 | 4,469 | 1,439 | 1,422 | 1,348 | 26 | 183 |

Accounted storage returned to zero after session termination at every size. For browser verification use the local servers described above, set $env:REFYN_ACCEPTANCE_OUTPUT = 'runtime/batch1' and run node scripts/browser-acceptance.mjs --foundation. Expect expanded type evidence at 1366 and 390 pixels. Manually check that editing a column policy through its inspector opens the same column, preview leaves the original version active, apply changes coverage, JSON still contains the token and undo restores coverage.

## Batch 2 verification

Windows 11, Python 3.15.2. The local regression run passed 205 backend tests and 68 frontend tests. The standard lint and build commands above still apply. SciPy references and Hypothesis tie checks are in backend/tests/test_decision.py. The candidate test compares mean, median, variance, standard deviation and both quartiles against the subsequent committed profile. Existing downloaded-bundle replay tests run with the rest of pytest.

Run from D:\Refyn in PowerShell.

```powershell
$env:PYTHONPATH = 'D:\Refyn\backend'
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_decision.py -q -s
foreach ($n in 1000,10000,40000) {
  .\backend\.venv\Scripts\python.exe scripts/benchmark.py --rows $n --runs 1 --output "runtime/batch2/final-$n.json"
}
```

One local run per eight-column synthetic size under shared load. Durations in milliseconds include the read, masking and response generation. Peak MiB is the process working-set high water mark. Accounted bytes after session end were zero for all sizes.

| Rows | Pearson matrix | Sensitivity | Missingness | Clean preview | Peak MiB |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 66 | 128 | 26 | 470 | 123 |
| 10,000 | 234 | 459 | 114 | 335 | 155 |
| 40,000 | 628 | 423 | 358 | 1,251 | 183 |

The 1,000-row preview included full impact. Larger fixtures exceeded the 50,000-cell impact limit. At 40,000 complete pairs Kendall was unavailable. Treat these as measurements of different eligible workloads. They do not predict hosted capacity.

Use the isolated local browser servers described above. With both running, execute the following in a third terminal.

```powershell
$env:REFYN_ACCEPTANCE_OUTPUT = 'runtime/batch2'
node scripts/browser-acceptance.mjs --decision
```

Expect desktop and narrow acceptance to pass. The additional Housing scenario checks version preservation while comparing floor_area_m2 and sale_price. With all 221 rows Pearson was 0.300424, Spearman 0.908910 and Kendall tau-b 0.746308. All three flag methods excluded a single observation in simulation, giving Pearson 0.908632 across 220 pairs. The independent test compares the IQR scenario with SciPy after removing the maximum price from a separate array. The browser then previews and applies a missingness policy for H0001, verifies two policy exclusions in V02 and checks report availability. Screenshots and browser-results.json remain in the ignored runtime directory.

## Batch 3 checks

From D:\Refyn in PowerShell run `backend\.venv\Scripts\python.exe -m pytest backend/tests/test_preparation.py -qs` for focused preparation checks and a synthetic 1,000-row preview timing. Run `npm.cmd --prefix frontend test` for the UI suite.

With a synthetic sample, open Data Quality, run a required check and download the rule. Paste it back and confirm matching counts. Inspect a column in Explorer, then follow Create feature and choose length on a text column. Check the new name, examples and Statistical impact before applying. Confirm undo removes the new column and redo restores it. In Clean, inspect group coverage and confirm no category suggestion is selected automatically.

## Refyn Next Batch 4

From the repository root in PowerShell, run

```powershell
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_pipeline.py -q
npm.cmd --prefix frontend test -- Pipelines.test.tsx
```

The focused suite checks round trips across fresh imports, secondary names, drift, dependency order, unsupported schemas, row selections, reuse versus refit, private category labels, rejection without mutation, committed snapshots, undo and exact bundle replay. Isolated Python subprocesses exercise generated script and notebook code using synthetic files and hostile strings. Notebook cells are executed in order without a running Jupyter server.

Manual check: import the synthetic customer sample, add a rename in Pipelines, assess compatibility, change its name and verify the confirmation disappears. Reassess, preview and confirm the active version stays unchanged until apply. Apply, export the project, re-import the sample, load the project and review the bindings. Under Export check workflow compatibility before downloading code. Verify undo returns to the previous version.

A local 1,000-row synthetic CSV run (trim, standardize, rename) measured 9 ms for assessment, 309 ms for preview, 22 ms for apply, 36 ms for project packaging, 15 ms for script generation and 13 ms for notebook generation. These are single-run observations, not service guarantees.

## Batch 5A verification

From D:\Refyn in PowerShell, with the existing development dependencies installed, run the following.

~~~powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check
Set-Location ..\frontend
npm.cmd run lint
npm.cmd test -- --maxWorkers=2
npm.cmd run build
Set-Location ..
~~~

Expect green tests, no lint errors and a frontend/dist build. To check manually, preview and confirm the synthetic Housing prices sample twice, choosing Add as another dataset the second time. Open Datasets, review an inner join on property_id and verify the many-to-many warning. The current sample yields 223 rows and 12 columns. Switch back to a source and append the two originals by name for 442 rows. Confirm deletion of the append and verify both originals remain.

In one local Windows FastAPI TestClient run with two synthetic 5,000-row inputs (unique six-digit string key and integer value), inner review took 1,310 ms and independent creation including replanning took 967 ms for 5,000 output rows. Append review took 320 ms and creation took 486 ms for 10,000 rows. Accounted bytes after session end were zero. A 500 by 500 duplicate group predicted 250,000 rows and was blocked in a 93 ms review. These are individual observations during local testing, not capacity guarantees.

## Batch 5B SQL verification

From D:\Refyn in Windows PowerShell, with the existing development environment, run the following commands.

~~~powershell
.\backend\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r backend/requirements-dev.txt
.\backend\.venv\Scripts\python.exe -m pip check
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check
Set-Location ..\frontend
npm.cmd test -- --maxWorkers=2
npm.cmd run lint
npm.cmd run build
Set-Location ..
$env:REFYN_FRONTEND_DIST = (Resolve-Path .\frontend\dist).Path
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
~~~

Expect no broken requirements, passing checks, a built frontend and the local server listening at http://127.0.0.1:8000. Stop it with Ctrl+C. For focused verification use .\.venv\Scripts\python.exe -m pytest tests/test_sql.py tests/test_hosted.py -q from backend. Run the full suite from a stable checkout. Editing the worker protocol during a regression run can leave the parent using an earlier protocol.

Import Housing prices twice as separate synthetic datasets. Open SQL and select Preview rows, then run the join example. Confirm that the result shows 50 rows. On the active table, group by bedrooms and calculate COUNT(*) and ROUND(AVG(sale_price),2). Expect seven groups, with 37 one-bedroom properties and an average price of 310008.11. Check the downloaded CSV and confirm that both source versions are unchanged. Check keyboard execution, cancellation, rejected table functions and a narrow viewport. Changing the active dataset clears the result.

Local Windows x64, Python 3.15.2 and DuckDB 2.0.1, using FastAPI TestClient during regression testing. Two synthetic tables held 10,000 rows of key and amount and 100 rows of key and label. One grouped sum took 870.6 ms. One join followed by a grouped sum took 918.4 ms. Both returned 100 rows. Windows GetProcessMemoryInfo reported a sampled peak working set of 54.2 MiB for each SQL worker. These measurements include cold process startup and input conversion. Memory excludes the API server and browser. Tracked storage returned to zero after session deletion. These individual observations are not hosted capacity estimates.

## Batch 5C acceptance

From D:\Refyn in PowerShell with the development dependencies installed, run the following commands.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\ruff.exe check app tests
Set-Location ..\frontend
npm.cmd ls --depth=0
npm.cmd run lint
npm.cmd test -- --maxWorkers=2 --testTimeout=20000
npm.cmd run build
Set-Location ..
```

Expect passing suites, no broken dependencies and a production bundle in frontend/dist. For a focused check from backend use `.\.venv\Scripts\python.exe -m pytest -q tests/test_assessments.py tests/test_analytics.py`. SciPy supplies independent KS, Wasserstein and squared base-2 Jensen-Shannon distance references in tests. The VIF fixture uses the two-predictor identity 1/(1-r²). Regression fixtures cover small medians alongside huge values and overflow-prone midpoints.

For a manual check, import two synthetic JSON arrays separately using Add as another dataset for the second. Give each 120 rows with i from 0 through 119. Use member_id M followed by i plus the file index (0 or 1), spend equal to i plus 30 times the file index except null every eleventh row starting at zero, and visits equal to 2i+1. Cycle region through West, East and North, replacing North with South in the second file. Set renewed and outcome_copy to no when i is divisible by five and yes otherwise.

Choose renewed for classification, member_id as identifier and the remaining four predictors. Expect 96 yes and 24 no, eight and three spend gaps respectively, a leakage warning and singular VIF on 109 complete rows. Compare the files with member_id as key. Expect one addition, one removal and 119 modifications. Spend KS is 28/109 and Wasserstein is 30. Region divergence is one third of a bit. Verify the JSON reports and check both layouts at 1366 by 900 and 390 by 844.

On 15 December 2026, Windows FastAPI TestClient requests used two synthetic 5,000-row, five-column imports. Classification with three features and one identifier took 1.663 s then 0.443 s. Comparison with five mapped pairs and one key took 0.915 s then 0.911 s. All four returned HTTP 200. GetProcessMemoryInfo reported 169.5 MiB peak working set for the entire Python process, already reached after import. Post-request working sets ranged from 64.5 to 160.9 MiB. These observations include the test harness, exclude Chrome and were taken during other tests. They cannot isolate incremental allocation or predict hosted capacity.

## Batch 6A acceptance | 16 December 2026

Run `npm.cmd test` twice from frontend with the default two-worker limit, then `npm.cmd run lint` and `npm.cmd run build`. Both runs passed 81 tests across 14 files. Lint and build passed with a Vite chunk size warning. The earlier backend run passed 325 tests. A fresh `.\.venv\Scripts\python.exe -m pytest tests/test_hosted.py -q` from backend passed 22 tests.

Serve frontend/dist through local FastAPI with isolated storage. Open each workspace directly, including /workspace/pipelines. Check sidebar fit at 1366 by 768, desktop spacing at 1440 by 900 and navigation collapse at 390 by 844. Check Escape in Datasets, preview discard, keyboard analytics tabs, horizontal table scrolling, SQL results and both assessment downloads.

Local headless Chrome captured 25 states per viewport in runtime/batch6a/verified. The layout and control label checks reported no findings. The accessibility tree check ran at 1366 only. Physical devices and screen readers remain untested.
