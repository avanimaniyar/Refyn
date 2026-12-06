# Refyn v1.0.0 release checklist

Candidate only. Hosting selection, public rollout, Git tagging and release publication remain pending.

## Clean installation and runtimes

- [ ] Confirm CI is green on the release revision. Windows x64 CPython 3.13 and 3.15 are verified locally. Linux execution requires an actual GitHub Actions run.
- [ ] Install runtime wheels from `backend/requirements.txt` with `--only-binary=:all: --no-deps`, then run `python -m pip check`. For tests use `backend/requirements-dev.txt`, which includes the same runtime lock. Keep direct requirements in the `.in` files for deliberate dependency updates.
- [ ] Use Python 3.13 for the first production trial. Use Node.js 26.14.0 and `npm ci` to install from the frontend lockfile. Node is needed during the build.
- [ ] Run Ruff, pytest, ESLint, Vitest and the production build from a fresh checkout. Start with the licensed operator fonts absent and verify system fallbacks. [Testing and CI](TESTING.md)

## Production trial configuration

Start with **one vCPU, 1 GiB RAM, 1 GiB of writable temporary disk, one ASGI worker, one replica and two concurrent workspaces**. Validate these starting requirements on the chosen host.

1. Serve `frontend/dist` at the root of the HTTPS origin. Route `/api/v1` and its descendants to Uvicorn before the SPA fallback. Serve existing asset paths directly and return 404 for missing assets. Block the docs and schema paths at ingress before applying the SPA fallback. Frontend navigation routes fall back to `index.html`, including a direct visit to `/workspace/analytics`. Unknown API routes return API errors.
2. Apply [backend/.env.example](../backend/.env.example) through the service manager. Set `REFYN_STORAGE_ROOT` to a private, dedicated, writable local directory. Use `REFYN_SECURE_COOKIE=1`, replace `REFYN_TRUSTED_HOSTS` with the actual public and health-check hosts and keep `REFYN_HIDE_API_DOCS=1` for Swagger, ReDoc and OpenAPI. The app reads its process environment.
3. From `backend`, run one worker without reload. For a local reverse proxy, use `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log`. If the proxy is separate, bind a private interface and trust only the actual proxy address or network. Prevent direct public access to Uvicorn. On ingress, preserve the public Host header, replace untrusted forwarding headers and enforce HTTPS.
4. Rate-limit new sessions and import previews at ingress. Bound concurrent requests, slow downloads, upload bodies and header/body read time. Allow a small multipart envelope over the file cap. The example uses 5 MiB uploads and 10,000 rows and 100,000 cells per dataset. Two parsing slots, two shared read slots and one profiling slot bound backend work. Export artifacts are capped at 32 MiB and XLSX exports allow 200,000 cells including headers. Check controlled 413 and 429 responses using bounded synthetic trials.
5. The example uses a 20-minute idle timeout, two-hour absolute timeout, 15-minute preview expiry and one-minute sweeps. Keep the private runtime directory off backups and out of static paths. Monitor managed storage and free disk separately from process memory.
6. Check `GET /api/v1/health` through ingress with an allowed Host. It returns 200 with `{"status":"ok"}`. Verify disk readiness and same-origin behavior separately with a sample import. Log route, status, duration and counts. Exclude request bodies, cookies, user filenames, query strings and candidate values. Review privacy and redaction on the selected provider. Existing API validation and storage errors use bounded public messages.

## Security, privacy and font checks

- [ ] Verify Secure, HttpOnly, SameSite=Strict cookies, mutation protection, foreign workspace rejection and restricted docs exposure.
- [ ] Check directory permissions, temporary retention, log redaction, and separation from deployment inputs and public static paths. Repeat targeted Git history and file review before publication.
- [ ] Provision the official General Sans and Switzer files only on the operator's own site under the ITF license. Preserve notices and keep these files out of Git and public release archives. Keep the SIL OFL notices for the bundled Instrument Serif and JetBrains Mono fonts. [Font provisioning](DESIGN_SYSTEM.md#operator-provisioned-typography)
- [ ] Preserve the repository MIT license and applicable notices for distributed third-party files. Review the actual release contents before distributing dependencies. The npm lock identifies MPL-2.0 Lightning CSS and CC-BY-4.0 caniuse-lite as development tooling.

## Smoke test, rollback and shutdown

- [ ] Verify HTTPS, direct SPA navigation, synthetic sample import and preview, operation apply, active-version Analytics and dataset and quality report downloads.
- [ ] Execute the downloaded replay bundle in a new environment using its requirements and the exact synthetic source bytes. Verify the selected fingerprint and existing-destination protection. Use an output filesystem with hard-link support.
- [ ] End the workspace and verify managed storage returns to baseline. Exercise throttling and cold restart with synthetic inputs.
- [ ] Keep a known-good source revision, dependency locks and frontend build together. To roll back, close ingress to new traffic, let active users save needed exports, drain downloads, and stop the single worker before starting the previous revision. Repeat health, routing and sample smoke checks before reopening. Restart invalidates existing sessions and active workspaces.
- [ ] To shut down, stop accepting new work, allow active workspaces to end, stop the backend and verify temporary storage handling against the host's retention policy.

## Known limitations

The application uses a single worker and ephemeral sessions. Larger reads can cause storage-lock contention. Local benchmarks establish neither provider capacity nor Linux execution. The lazy Plotly build warning remains. Host-specific TLS, routing, rate and connection limits, logging, cold starts, resource usage and clean Linux execution require verification before public launch.

## Proposed v1.0.0 release summary

Refyn is a browser workspace for temporary CSV, Excel and JSON data preparation. It profiles datasets, explains quality findings and previews cleaning and structural changes before applying them. Users can inspect, compare, undo and redo immutable versions, analyze the active dataset, and download datasets, a printable quality report, transformation history and fingerprint-verified Python replay.

This release candidate adds pinned dependency installs, continuous integration, repeatable API and browser acceptance, and an operator guide for configuring a small, privacy-conscious demonstration.
