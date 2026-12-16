# Refyn hosted demo on Render

Milestone 14B prepares one Render Free Docker Web Service. It serves the React build and FastAPI on one HTTPS origin. A new release requires an approved revision and the verification checks below.

## What Render documents

- The Free Web Service has 512 MB RAM, 0.1 CPU and one instance. Render manages TLS, redirects public HTTP to HTTPS and forwards requests to the service's HTTP port. The default port is 10000. [Compute plans](https://render.com/docs/compute-plans) [Web Services](https://render.com/docs/web-services)
- After 15 idle minutes the service can sleep. Waking typically takes about a minute. Sleep, restart and redeploy erase filesystem changes. Free Web Services have no persistent disk or SSH. [Free tier](https://render.com/docs/free)
- The 750 included instance-hours reset monthly and are shared by Free services in the workspace. Build minutes and outbound bandwidth also count against workspace allowances. Without a payment method, excess bandwidth can suspend services and excess build minutes can pause new builds. With a payment method, overages can incur charges. [Free tier allowances](https://render.com/docs/free) [Billing FAQ](https://render.com/docs/faq#all-of-my-services-run-on-free-instances-can-i-still-be-billed)
- The Blueprint supports a Docker runtime, Free plan, root build context, HTTP health check and manual deploys. Render sets the health request's Host to its assigned subdomain or a verified custom domain. [Blueprint fields](https://render.com/docs/blueprint-spec) [Health checks](https://render.com/docs/health-checks)

## Refyn Next upgrade gates

1. Keep the current Render revision and settings for rollback. With separate authorization, commit only reviewed files on development/refyn-next, push that branch and open a pull request into main. Keep runtime evidence, private fonts and local credentials out of Git. Check the diff again if main changes.
2. Require both Ubuntu backend jobs (3.13 and 3.15), Node frontend and Render Free container verification on the current PR. Inspect Linux DuckDB results, the 512 MiB memory ceiling, zero swap allowance, peak bytes, zero OOM events, session isolation, combined assessment rejection, cleanup and shutdown logs. Investigate low headroom before approval. The local Windows smoke test does not measure container capacity.
3. Once approved, merge the reviewed PR in GitHub. Wait for main CI and manually dispatch Render Free container verification on main. Verify both runs reference the exact merged SHA. Stop on any failure or newer unverified revision.
4. With deployment approval, use the existing Free Docker service, automatic deployment off. Choose Manual Deploy and deploy the verified commit. Keep REFYN_PROFILE=hosted. Do not create a second service. Check health, HTTPS, all eleven routes, SQL page and API 404s, a synthetic import, preview, assessment, export and session deletion. If unhealthy, redeploy the recorded known-good commit and repeat smoke checks. Rollback cannot restore workspaces.

The hosted checks run on pull requests targeting main and by manual dispatch. They include a 500,000-cell input, a second dataset exceeding the combined assessment allowance, a separate session with a pipeline preview, keyed join, regression readiness and drift analysis. Local results and earlier release measurements below do not certify this revision on Render.

## Deploy after approval

1. Run the checks below against the intended release revision. Confirm its CI and image build are green and keep the known-good revision available.
2. In Render, use a Hobby workspace without a payment method for the zero-cost trial. Review included hours, bandwidth and pipeline minutes in **Billing**. Choose the standard build pipeline. Use a single **Free** Web Service and leave automatic deploys off. Confirm the chosen region, service plan and usage controls in the Dashboard.
3. Apply the repository's [Blueprint](../render.yaml), or create a Web Service manually with **Docker**, root build context, Dockerfile path `./Dockerfile`, no custom start command, and health check path `/api/v1/health`. Blueprint creation can start a deploy. Use the assigned `onrender.com` hostname for this trial.
4. With the settings below, confirm the first deploy turns healthy, the public URL redirects HTTP to HTTPS, and the health response is HTTP 200 with `{"status":"ok"}`. Run the synthetic acceptance checks below. Verify health timing, proxy timeouts, public origin/Host handling, platform logging and runtime metrics against the actual service before advertising it.

## Configuration

The Docker image already sets the hosted profile, build path, storage root and numerical library thread limits. Render supplies `PORT` and `RENDER_EXTERNAL_HOSTNAME` for this service. No application credentials are needed. [Render environment variables](https://render.com/docs/environment-variables)

| Setting | Hosted value |
| --- | --- |
| REFYN_PROFILE | `hosted`. Leaving it unset selects the existing local behavior and default limits. |
| REFYN_FRONTEND_DIST | `/srv/refyn/frontend`. The baked Vite build. |
| REFYN_STORAGE_ROOT | `/tmp/refyn/workspaces`. Dedicated writable temporary storage, outside all public directories. |
| REFYN_TRUSTED_HOSTS | Optional comma-separated exact hostnames. The app adds Render's assigned hostname. Outside Render supply the actual hostname, without a port, for hosted tests. |
| PORT | Supplied by Render. The image defaults to `10000`. |

The hosted app forces Secure cookies and hides Swagger, ReDoc and OpenAPI. Uvicorn ignores forwarding headers. Render enforces public HTTPS. The app validates the Host and, when present, requires a mutation Origin matching that Host over HTTPS. Existing mutation headers, SameSite=Strict and HttpOnly cookies, ownership checks, source retention and atomic snapshot publication still apply. Hosted workspaces use page entry, navigation or user activity to refresh their state. The 30-second session polling used locally is disabled.

### Hosted limits

Byte values use binary MiB. All row, column, cell and storage limits apply together. The serving process enforces the numbers below. Positive integer environment overrides take effect at restart. The upload control and its privacy dialog display limits from the running service. Export capabilities include the configured artifact limits.

| Resource | Hosted default | Override |
| --- | ---: | --- |
| Upload | 5 MiB | REFYN_MAX_UPLOAD_BYTES |
| Dataset rows / columns / cells | 25,000 / 50 / 500,000 | REFYN_MAX_ROWS / REFYN_MAX_COLUMNS / REFYN_MAX_CELLS |
| XLSX expanded input | 8 MiB | REFYN_MAX_XLSX_BYTES |
| Active anonymous workspaces | 2 | REFYN_MAX_IMPORT_CLIENTS |
| Versions per dataset including original | 10 | REFYN_MAX_VERSIONS |
| Snapshot or candidate snapshot | 12 MiB | REFYN_MAX_SNAPSHOT_BYTES |
| Temporary storage per workspace / service | 64 MiB / 128 MiB | REFYN_MAX_SESSION_BYTES / REFYN_MAX_RUNTIME_BYTES |
| Pending import previews | 2 service-wide | REFYN_MAX_PENDING_PREVIEWS |
| Pending transformation candidates | 1 per workspace | Existing ownership and replacement rules |
| Export artifact / XLSX export cells including headers | 16 MiB / 100,000 | REFYN_MAX_EXPORT_BYTES / REFYN_MAX_EXPORT_XLSX_CELLS |
| Workspace inactivity / absolute lifetime | 15 minutes / 2 hours | REFYN_SESSION_IDLE_SECONDS / REFYN_SESSION_ABSOLUTE_SECONDS |
| Import and transformation preview lifetime / cleanup interval | 15 minutes / 60 seconds | REFYN_PREVIEW_TTL_SECONDS / REFYN_TRANSFORM_PREVIEW_TTL_SECONDS / REFYN_CLEANUP_INTERVAL_SECONDS |

Source files, snapshots and staged candidates share the temporary storage budgets. Large datasets may hit storage capacity before reaching ten versions. Exports are generated in memory with a size cap. Export before leaving the demo. Cold starts, restarts or a rollback can erase all existing workspaces, and Refyn cannot recover them.

### Request admission and privacy

- Session POSTs and upload POSTs each have a service-wide rolling budget of 12 attempts per minute. Overrides are `REFYN_SESSION_ATTEMPTS_PER_MINUTE` and `REFYN_UPLOAD_ATTEMPTS_PER_MINUTE`. A budget or admission rejection returns HTTP 429 with retry guidance. These budgets use bounded, process-local state and reset on restart. They are shared across visitors, so one visitor can temporarily consume a budget.
- The app admits up to 12 concurrent API requests excluding health (`REFYN_MAX_API_REQUESTS`). Dataset and transformation requests share one work slot (`REFYN_MAX_DATA_REQUESTS`) and wait up to 10 seconds for it. This includes import, analytics and exports. Concurrent data work and queue depth affect response time on 0.1 CPU.
- Uvicorn sheds work at its connection/task admission threshold of 32 (`REFYN_MAX_CONNECTIONS`), uses a listen backlog of 32 and limits idle HTTP keep-alive to three seconds. The HTTP-only server disables WebSockets. These are application-side admission controls. Render manages public connections, including incomplete headers and socket timeouts, and its actual behavior must be verified. Upload parsing enforces the file limit plus a 16 KiB multipart envelope with a 30-second read deadline. Other API mutation bodies have a 4 KiB limit and the same read deadline.
- Access logging is disabled. Uvicorn reports unexpected exceptions with a generic message. Review Render logs for startup, restart and memory events. Keep request bodies, query parameters, filenames, operation parameters and credentials out of any additional logs.
- The public image includes the bundled OFL fonts and notices. Public builds omit the General Sans and Switzer font declarations and use system fallbacks. An operator's own build adds a declaration for each locally provisioned licensed font. [Font provisioning](DESIGN_SYSTEM.md#operator-provisioned-typography)

## Verify locally

From `D:\Refyn` with the existing development environment:

```powershell
backend\.venv\Scripts\python.exe -m pip check
backend\.venv\Scripts\python.exe -m ruff check --no-cache backend scripts/benchmark.py
backend\.venv\Scripts\python.exe -m pytest backend/tests -q
Push-Location frontend
npm ci
npm run lint
npm test
npm run build
Pop-Location
```

Expect Ruff and the suites to pass and Vite to produce `frontend/dist`. The existing lazy Plotly chunk can trigger a size warning. `backend/tests/test_hosted.py` checks production routing, HTTPS session security, ownership, rate and body limits, bounded concurrency and synthetic CSV, XLSX and JSON lifecycle including replay.

To verify the built frontend in Chrome using a local HTTP listener, start the hosted app in a dedicated PowerShell tab. This listener is for routing checks. Use the HTTPS test client or the later Render HTTPS trial to verify mutations.

```powershell
Set-Location D:\Refyn
$env:REFYN_PROFILE = 'hosted'
$env:REFYN_FRONTEND_DIST = 'D:/Refyn/frontend/dist'
$env:REFYN_STORAGE_ROOT = 'D:/Refyn/runtime/hosted-smoke'
$env:REFYN_TRUSTED_HOSTS = '127.0.0.1'
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8314 --workers 1 --no-proxy-headers --no-access-log
```

From a second tab at the repo root:

```powershell
$env:REFYN_ACCEPTANCE_URL = 'http://127.0.0.1:8314/'
$env:REFYN_ACCEPTANCE_OUTPUT = 'runtime/milestone-14b-browser'
node scripts/browser-acceptance.mjs --hosted-routes
```

Expect a pass for direct navigation and hard refresh on all eleven hosted workspace routes. Stop the server with Ctrl+C.

### Container gate on GitHub Actions

After the [workflow](../.github/workflows/container-verification.yml) is on the default branch, open **Actions**, select **Render Free container verification**, choose **Run workflow**, and select the branch containing the release candidate. Run it on the revision you intend to deploy. GitHub requires write access to dispatch it. [Manually running a workflow](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)

The runner builds the existing Dockerfile and uses its hosted defaults. Docker limits container memory to 512 MiB (536,870,912 bytes) with zero additional swap. The test service and its temporary HTTPS proxy bind to loopback. Chrome trusts the temporary certificate by its public-key pin, while the HTTP test client trusts only that added certificate alongside its regular roots. The proxy preserves Host and Origin and forwards to the production HTTP listener. This exercises Secure cookies without assuming that GitHub runs behind Render. [Docker memory constraints](https://docs.docker.com/engine/containers/run/#user-memory-constraints)

The workflow reuses the Chrome script for direct route navigation and refresh, sample import, profiling, quality, a cleaning preview and apply, analytics after Undo and Redo, report export, and workspace termination. It also checks genuine API 404s, untrusted Host and Origin rejection, two isolated workspaces, a 500,000-cell CSV, CSV export, third-workspace rejection, and oversized upload rejection.

In the run summary, **Current cgroup usage** is the reading after acceptance, and **Peak cgroup usage** is the kernel-recorded high-water mark since container start when supported. Docker samples show periodic usage during testing and can miss short spikes. Docker's displayed usage can differ from cgroup readings because they account for cache differently. A pass requires successful functional checks, usable memory measurements, no reported OOM or restart, and a completed shutdown. Unexpected upstream 5xx, application error logs and abnormal termination fail the job. If the peak is close to the cap, review the reported headroom before approving the demo. The diagnostics step removes the container even when acceptance fails.

A green run validates the image under GitHub runner conditions. Render Dashboard settings, CPU performance, managed TLS, cold starts and edge behavior still need the live checks below.

### HTTPS acceptance on Render

Use synthetic inputs. Visit all eleven hosted workspace routes directly and refresh. Import each supported format or use a synthetic sample. Review Quality, preview and apply a change, confirm Analytics uses the changed version, undo/redo, then download data, the quality report and replay. Check that another browser session cannot read the dataset. Verify oversized input returns 413, a third anonymous workspace and excessive write attempts receive 429, and the docs, missing static files and unknown API routes return genuine 404s. End both workspaces and confirm their datasets are unavailable. Let the service idle naturally, then record actual wake time and session loss.

## Monitor and roll back

Review service memory, CPU, restarts, health and build logs in Render. Track included usage from the workspace Billing view and keep automated deploys off. Inspect latency and quota errors with bounded synthetic checks. Lower hosted limits or suspend the trial if memory or included allowances are insufficient. Keep monitoring checks infrequent so they do not defeat idle sleep.

For a regression, export any needed results while the current instance is available. Open the service's Deploys page and select Rollback on the known-good deploy. Free services support rollback to one of the two preceding deploys. If the intended revision is outside that window, manually deploy the known-good commit. Check Dashboard environment settings against the chosen revision and rerun health and synthetic acceptance checks. Rollback cannot restore ephemeral files or sessions. [Render rollbacks](https://render.com/docs/rollbacks) [Free rollback limits](https://render.com/docs/free)

## Milestone 14B verification record

Windows local verification used Python 3.15.2 and Node.js 26.14.0. The backend suite passed 190 tests, including hosted CSV, XLSX and JSON import-to-export and standalone replay. The frontend suite passed 64 tests. Ruff, ESLint, the dependency check and the Vite build passed. Chrome loaded and refreshed all eight workspace routes from the built app over localhost.

A separate in-process hosted smoke test imported 25,000 synthetic CSV rows across 20 columns, reaching 500,000 cells. Import and confirmation took 4.19 seconds, the analytics summary took 4.02 seconds and CSV export took 1.14 seconds on that run. The source was 1,945,070 bytes and the CSV export was 1,970,071 bytes. These measurements describe the local Windows run.

## Container and live verification results

The GitHub container verification reported a peak cgroup reading of **137,981,952 bytes** (131.59 MiB) under the 512 MiB cap. This was an individual GitHub runner observation, separate from the Windows process measurements and from Render memory usage.

Milestone 14D verified [the live Render service](https://refyn-pr4m.onrender.com/) at the reported deployment revision `b8c9bb8`. HTTP redirected to HTTPS with 301 and the health endpoint returned 200. Chrome opened and refreshed all eight workspace routes. All three synthetic samples and synthetic CSV, XLSX and JSON uploads passed. Live checks covered profiling, quality assessment, cleaning and structural changes, undo/redo, version comparisons, statistics, charts and insights, dataset and HTML report downloads, and replay bundle download. Independent Chrome contexts confirmed ownership isolation. Secure cookies, mutation protection, disabled API documentation, and the 5 MiB, row, column and cell rejections were verified. Test workspaces were ended.

The health request took 469 ms. Individual deep-link navigations took 333–1,114 ms and refreshes took 435–683 ms. Small upload previews took 95–115 ms, profile, quality and analytics reads took 86–97 ms, and dataset, report and replay downloads took 123–278 ms. These are single verification observations with synthetic inputs. No confirmed cold start, restart, Render memory or sustained throttling measurements were recorded. [Testing details](TESTING.md#milestone-14d-live-verification)
