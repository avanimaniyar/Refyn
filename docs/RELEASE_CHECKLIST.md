# Refyn Next release checklist

Render serves the merged main revision `3a57493`. See the [production checks and open publication gates](releases/v1.0.0.md). Repository publication, tagging and release remain pending. The earlier candidate checklist below records the pre-merge review.

## Batch 6B evidence and remaining gates

On 16 December 2026 the Windows suites passed 326 backend and 81 frontend tests. One concurrent run timed out waiting for the import screen to change. The isolated final suite passed with unchanged timeouts. Ruff lint and formatting, pip check, npm ls --all, ESLint and the production build passed. The large Plotly chunk warning remains.

The built app served all 12 local workspace routes with and without trailing slashes. In hosted mode Chrome opened and refreshed all 11 supported routes through a local HTTPS proxy. The HTTP checks exercised disabled SQL, isolation, a synthetic 500,000-cell file, combined assessment limits, join publication, pipeline preview and discard, readiness, drift, exports and session cleanup. This Windows process had no container memory ceiling.

The local review covered tracked files and reachable Git history (28 commits), with filename and credential-pattern checks. No suspected private datasets, runtime outputs, restricted font binaries or credential matches were identified. Instrument Serif and JetBrains Mono have bundled OFL notices. General Sans and Switzer are ignored operator files excluded from Docker. Never publish a locally generated dist folder that includes those files.

The frontend lock records licenses for all package entries. Lightning CSS (MPL-2.0) and caniuse-lite (CC-BY-4.0) are development dependencies. Python metadata includes MIT DuckDB, BSD Pandas and development-only MPL Hypothesis. Preserve distribution notices, including bundled numerical libraries. This metadata review does not certify every binary or remote ref.

- [ ] Review GitHub secret scanning and dependency alerts before public access. Confirm distribution notices and the public build without operator fonts.
- [ ] Require Linux SQL and both Python jobs, clean Node install and browser acceptance in the production image. Record memory peak, OOM events and graceful shutdown for the intended revision.
- [ ] Follow the [upgrade gates](DEPLOYMENT.md#refyn-next-upgrade-gates) before any merge or deployment.

## Clean installation and runtimes

- [ ] Confirm CI is green on the release revision. Batch 6B ran locally on Windows x64 CPython 3.15. Require the 3.13 and 3.15 CI jobs. Linux execution requires an actual GitHub Actions run.
- [ ] Install runtime wheels from `backend/requirements.txt` with `--only-binary=:all: --no-deps`, then run `python -m pip check`. For tests use `backend/requirements-dev.txt`, which includes the same runtime lock. Keep direct requirements in the `.in` files for deliberate dependency updates.
- [ ] Use Python 3.13 for the first production trial. Use Node.js 26.14.0 and `npm ci` to install from the frontend lockfile. Node is needed during the build.
- [ ] Run Ruff, pytest, ESLint, Vitest and the production build from a fresh checkout. Start with the licensed operator fonts absent and verify system fallbacks. [Testing and CI](TESTING.md)

## Production trial configuration

Use the single Render Free Docker Web Service defined in [render.yaml](../render.yaml). [Deployment guide](DEPLOYMENT.md)

- [ ] Run the manual GitHub Actions container verification against the release revision. Review the memory readings, synthetic acceptance results and clean shutdown. [Container gate](DEPLOYMENT.md#container-gate-on-github-actions)
- [ ] Confirm Free compute, the standard build pipeline, billing settings and included allowances in the Dashboard. Confirm the service health check, public HTTPS hostname, trusted Host and temporary storage.
- [ ] Verify observed 413, 429 and server admission behavior. Confirm proxy timeouts and connection limits during a controlled trial with synthetic inputs.
- [ ] Confirm the container image contains only the intended application, build and licensed-to-distribute font files. Check that the runtime UID can write its dedicated storage root.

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

The application uses a single worker and ephemeral sessions. Larger reads can cause storage-lock contention. Local benchmarks establish neither provider capacity nor Linux execution. The lazy Plotly build warning remains. Verify Render TLS, edge behavior, platform logs, cold starts, and container resource usage before public launch.

## Proposed v1.0.0 release summary

Refyn is a browser workspace for temporary CSV, Excel and JSON data preparation. It profiles datasets, explains quality findings and previews cleaning and structural changes before applying them. Users can inspect, compare, undo and redo immutable versions, analyze the active dataset, and download datasets, a printable quality report, transformation history and fingerprint-verified Python replay for eligible single-source histories. Joined and appended inputs cannot be reconstructed by replay. Pandas scripts and notebooks cover a subset of operations. SQL runs locally only.

This release candidate adds pinned dependency installs, continuous integration, repeatable API and browser acceptance, and an operator guide for configuring a small, privacy-conscious demonstration.
