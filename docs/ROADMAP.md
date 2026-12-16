# Implementation roadmap
Planning only; no implementation or tests claimed. Build small vertical slices. Every milestone: inspect current state, implement scoped functionality, test, report actual results and manual acceptance steps, propose commit message. Do not push automatically.

1. Initialization: inspect repo, add planning docs/AGENTS, scaffold React/Vite/TS and FastAPI, gitignore/env example, health endpoint and smoke tests; verify local run. No fake features. Verify available toolchain versions first.
2. Design system and shell: brand tokens, accessible reusable controls, import home and navigation skeleton; no hardcoded analytic outputs; empty states.
3. Ingestion + minimum session/storage foundation: anonymous isolation, temporary storage, sample generators, staged CSV import/preview/confirm; then XLSX and JSON; test parsing, limits, source preservation. Session isolation must precede handling uploads from multiple users.
4. Complete storage/session management: expiry, cleanup, quotas, snapshot serialization compatibility and concurrency; test isolation and recovery behavior.
5. Profiling/explorer: real metrics and server-side pagination, column inspector, typed filter/sort and overview.
6. Quality: implement documented formulas, applicability, detectors, recommendation rules and issue UI; verify against fixtures.
7. Transformation infrastructure: registry, candidate preview, locks, version-bound apply, immutable snapshots, atomic commits, history metadata; test preview unchanged, stale rejection, failures.
8. Cleaning: missing methods, duplicates, outlier detection/explicit removal, text/category, type conversions, each with tests and preview.
9. Transform: rename/select/drop/reorder columns, filter and sort; verify stable IDs and structural effects.
10. History: undo/redo/restore, branch discard confirmation, comparisons, original protection.
11. Analytics: descriptive statistics, 6 charts, Pearson and rule-based insights; check edge cases and version scope.
12. Export: CSV/XLSX/JSON, printable HTML, reproducible Python. Execute generated scripts in controlled test environment against fixtures and compare values/schema/ordering to intended outputs. No user code execution service.
13. Integration/security/performance: end-to-end flows, session isolation, malformed uploads, XSS/CSRF, resource benchmarks, concurrency, accessible UI and responsive polish. Set real quotas using measurements.
14. Deploy: evaluate current free hosting and limits, local fallback/demo; no paid service without approval, no sensitive production uploads. Verify actual public behavior.
15. Portfolio: README with verified features, screenshots/demo, architecture and algorithm explanations, resume/LinkedIn and interview preparation. No invented metrics.

V1/V2 scope in PRODUCT.md. Earlier plan put ingestion before sessions; corrected here to ensure minimum session/storage safeguards before accepting files. Detailed implementation can adjust milestone order when justified and documented.

Milestone 07 now implements the common registry, preview, comparison and atomic candidate publication path. Rename column is the reference operation. The broader Transform UI, cleaning, history navigation and export stay in their designated milestones.

## Milestone 13 backlog from Milestone 09

- [x] Keep mobile evidence readable in a locally scrolling table.
- [x] Keep Apply and Discard available through a sticky preview action group.
- [x] Disable Generate preview while required configuration is incomplete and explain what is needed.

Milestone 11 implements the active-version Analytics workspace, including descriptive summaries, distribution and relationship charts, time aggregation and deterministic insights. Retained-version comparisons are available in History. Export remains Milestone 12.

Milestone 12 delivers retained-version exports, printable HTML reports, lineage JSON and local verified Python replay. Integration, security and performance work beyond this export scope remains in Milestone 13.

Milestone 13C adds automated API and keyboard browser acceptance, verifies Python 3.13 on Windows x64, resolves partial replay publication and measures shared storage-lock contention. See [testing and performance](TESTING.md). Public-host validation and deployment remain pending.

Milestone 13D pins runtime and test installations, adds Linux GitHub Actions checks and verifies clean local Windows setup. The [release checklist](RELEASE_CHECKLIST.md) includes the proposed v1.0.0 summary. The first hosted Linux run and provider-specific deployment validation remain pending.

Milestone 14B prepares a single Render Free Web Service, same-origin Vite and FastAPI routing, and an opt-in hosted profile with bounded admission and temporary storage. Container memory validation and Render Dashboard and edge checks are release gates. [Deployment guide](DEPLOYMENT.md)

## Refyn Next Batch 3

Advanced preparation, contextual quality evidence and reusable JSON checks extend the existing registry. Recipe composition, standalone Pandas generation and notebooks remain outside this batch.

## Refyn Next Batch 4

Portable recipes, original-based pipeline editing, historical impact evidence, project restoration and readable Python and notebook exports are available. Remaining work includes expanding operation-specific Pandas equivalence, richer controls for nested parameters and broader performance measurements.
