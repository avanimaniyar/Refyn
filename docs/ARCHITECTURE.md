# Architecture — planning baseline
Client/server, REST JSON, modular monolithic FastAPI backend, single repository and initially single backend process. Browser renders React; backend owns data, operations, scores and statistical calculations. Serve same-origin in production where practical; Vite proxy locally. No traditional database initially.

## Stack
Frontend: React, TypeScript, Vite, Tailwind, shadcn/ui foundations, Lucide, React Router, TanStack Table/Query, Zustand only for shared UI state, Plotly.js. Backend: Python, FastAPI/Pydantic, Pandas, NumPy, SciPy where useful, openpyxl, PyArrow (conditional on round-trip tests). Git/npm/Python venv; Pytest, FastAPI TestClient, Vitest, React Testing Library, Playwright, GitHub Actions. Pin compatible versions during setup. DuckDB/scikit-learn/database/Redis/Celery deferred.

## Storage and identifiers
Hybrid: temporary filesystem authoritative for immutable snapshots; bounded RAM for active processing, not all history. Session > workspace > dataset > versions; independent random identifiers, stable row/column identities (internal, not included in user exports or statistics). Keep source bytes separately from parsed original. Use Parquet with explicit schema and sidecar metadata if round-trip preserves supported types/values; do not use unsafe pickle or silently stringify mixed values. For unsupported mixed types, choose a tested tagged representation or reject with explanation pending supported policy. JSON metadata for manifest, operation history, import configuration and schema. No public access to temporary directories. Version-specific cached profiles/quality, bounded and invalidated as appropriate.

Proposed directory: runtime/<server-generated session>/<workspace>/<dataset>/{original,versions,metadata,previews}. No user-supplied paths. Atomic commits: write candidate and metadata first, validate, atomically replace authoritative manifest, only then remove discarded files; recover or clean orphan files. Dataset-level lock on mutation/restore/cleanup; concurrent readers use immutable snapshots with lifetime protection. Version IDs never reused; redo discarded only after successful new commit and warning. Undo and redo move the active pointer. Restore original publishes a new version based on the original snapshot. No arbitrary branching initially. Refuse new commits when quota exceeded rather than silently deleting available history.

## Sessions and proposed limits
Anonymous cryptographically random credential in HttpOnly SameSite cookie, Secure in production. Server-side ownership checks for every resource, CSRF token/origin checks for mutations. Refresh/same-browser tabs can resume while credential and files survive; no guarantee after process/host restart. End session invalidates access immediately and cleans files when safe. Idle 2h, absolute 24h, preview 15m, cleanup interval 5m; server authoritative, do not let passive polling extend idle timeout; protect in-flight work and deny expired access. Proposed 20 MiB upload, 100k rows, 100 columns, 2m cells (all apply), pages 25/50/100, scatter sample 5k with deterministic seed and disclosure, one pending preview per dataset. Additional bounded decompression, disk, version count, process memory, concurrency, runtime and global session limits must be set and tested before public deployment. Suggested starting local version cap 20 including original; provisional, no silent eviction. Measure peak RSS as well as DataFrame deep memory. Disk snapshots reduce retained RAM, not peak parsing/operation memory.

## Engines
Ingestion -> validate/parse -> user confirms import -> register immutable V01 -> profile. Inspect headers without silently mangling duplicate/blank names; propose explicit mapping. Preserve identifier leading zeros, distinguish literal strings from null tokens, flag ambiguous dates, preserve raw source; explicitly record parser options and confirmed type conversions. JSON only flat record arrays initially; reject nested structures clearly. XLSX only, no macros or formula execution; bound expanded archive and explain cached formula value limitations. Check limits during parsing where possible, not solely afterward.

Operation registry: operation key, typed params, compatibility validation, pure candidate function, impact calculation, script emitter. Preview binds session/dataset/base version/params and candidate; no active mutation. Apply checks ownership, expiry, active version and idempotency under lock; commit exactly the reviewed candidate or deterministic equivalent. Failed/discarded previews leave data unchanged. Invalidate previews on parameter/version changes. Recompute or invalidate version-specific caches. Stable IDs survive sort/rename/drop; schema changes tracked. Forward/backfill uses current order, explicitly warned. Analytics chart payloads calculated server-side, rendering client-side, sampling disclosed. Exports do not create versions.

## Security and testing
Rate-limit and bound uploads/expanded XLSX/JSON, parsing and computation; validate content, sanitize filenames, use nonpublic storage; no secrets or dataset values in logs. Escape HTML and safe-serialize generated Python literals, never eval. CSV spreadsheet formula injection warning and explicit safe export option; Excel literal strings not executable formulas. Protect session/preview IDs, disable public debug, restrict CORS, use HTTPS. Verify session separation, concurrent apply, atomic failure, expiration cleanup, malformed files, mixed-type round-trips, code reproduction and end-to-end flows. Free hosting capacity and dependency compatibility unverified; local deployment first.

## Implemented workspace storage and sessions

Milestone 04 extends the ingestion store. The FastAPI worker holds a single exclusive OS file lock on `runtime/ingestion`. Anonymous session credentials, idle deadlines and the current dataset pointer live in memory. Each random `workspace-<id>` directory contains `session.json` with the internal session ID, creation time and absolute expiry, and random `import-<id>` artifact directories. An artifact stores the exact source bytes in `source`, the committed dataset and original import configuration in `dataset.json`, and immutable snapshot/operation metadata pairs under `versions/<version-id>/`. Parsed previews get candidate snapshots before confirmation. The initial manifest commits the reviewed candidate as the immutable original without reparsing it.

Each stored version has an independent random ID, a per-dataset label such as V01, a parent pointer, dimensions, and creation time. The active and original ID references are separate. A row carries its own random identity alongside its tuple of values. Each column carries a random ID alongside its name. Future readers and writers carry these identities explicitly when rows move or columns are renamed or reordered. The internal version writer requires the expected active version and preserves old snapshots. Row and column IDs never enter preview cells or public dataset metadata.

### Snapshot format evaluation

PyArrow 26.0.1 ran as a Windows x64 CPython 3.15.2 wheel in an isolated evaluation directory. A typed Parquet fixture round-tripped integers, decimal scale, nulls, booleans, Unicode, empty strings, literal tokens, dates, datetimes, row IDs and column metadata. Ordinary Arrow inference rejected a mixed-value column, and a missing JSON key and explicit null both became null. A presence bitmap and an explicit tagged value schema could address these gaps in Parquet. Refyn retains the versioned UTF-8 tagged JSON Lines codec for now because it provides a lossless round trip with the current ingestion types and no new production dependency. The isolated probe output is in `runtime/milestone-04/pyarrow-probe.txt`.

The snapshot header stores ordered (ID, name) column pairs. Each subsequent line stores one row ID and its ordered values. Strings, arbitrary-size supported integers, finite floats, booleans and explicit null use JSON primitives. Closed tags preserve absent fields, Decimal precision and scale, dates, datetime/time offsets and fold, durations and non-finite values. NumPy scalars use corresponding Python scalar values. Decoding recognizes a fixed set of formats and tags. The codec does not evaluate uploaded code or use pickle. JSON Lines is stream-written in bounded blocks; reading a selected snapshot materializes it in memory. JSON Lines costs more disk than compressed columnar formats and does not provide column pruning.

### Lifecycle, concurrency and limits

Successful explicit session creation/reuse, staging, reparsing, confirmation, cancellation and internal version publication refresh idle time. Passive reads, health checks, browser polling and repeats of the last confirmation leave the deadline unchanged. The earlier of the idle and absolute deadlines ends the session and the associated datasets, versions and previews. A pending preview also has its own shorter deadline, clipped to the session expiry when it is issued. The successful staging of a new file replaces that session's earlier pending preview. Confirmation of a replacement is bound to the active dataset and version observed when the preview was created.

A process-wide reentrant lock serializes publication, ownership checks, version reads, quota accounting and cleanup. Parsing runs outside that lock with the existing two request slots. Cleanup invalidates expired or terminated sessions immediately and defers physical deletion when a candidate writer still has a lease. Snapshot/version files are opened exclusively and flushed before the complete manifest is installed with a same-directory atomic replace. A failed write leaves original/active references and pending replacement state intact. The last successful confirmation is idempotent while its dataset remains active. Abandoned candidates are cleaned after failures, and failed ordinary deletions are retried while still counting against quota. Restart invalidates all cookies and scavenges managed directories under the exclusive lock. If startup cleanup fails, the service fails closed and can retry on the next startup. This design is for one worker on a local filesystem. It does not provide cross-process consistency or power-loss durability.

| Provisional cap | Default | Process environment setting |
|---|---:|---|
| Uploaded bytes | 20 MiB | `REFYN_MAX_UPLOAD_BYTES` |
| Data rows | 100,000 | `REFYN_MAX_ROWS` |
| Columns | 100 | `REFYN_MAX_COLUMNS` |
| Total cells | 2,000,000 | `REFYN_MAX_CELLS` |
| Expanded XLSX bytes | 64 MiB | `REFYN_MAX_XLSX_BYTES` |
| Per snapshot | 48 MiB | `REFYN_MAX_SNAPSHOT_BYTES` |
| Per session storage | 160 MiB | `REFYN_MAX_SESSION_BYTES` |
| Application runtime storage | 512 MiB | `REFYN_MAX_RUNTIME_BYTES` |
| Preview rows | 10, capped at 25 | `REFYN_PREVIEW_ROWS` |
| Concurrent sessions | 12 | `REFYN_MAX_IMPORT_CLIENTS` |
| Pending previews, application-wide | 12, at most one per session | `REFYN_MAX_PENDING_PREVIEWS` |
| Retained versions per dataset | 20, including original | `REFYN_MAX_VERSIONS` |
| Session idle timeout | 2 hours | `REFYN_SESSION_IDLE_SECONDS` |
| Session absolute lifetime | 24 hours | `REFYN_SESSION_ABSOLUTE_SECONDS` |
| Preview timeout | 15 minutes | `REFYN_PREVIEW_TTL_SECONDS` |
| Cleanup interval | 5 minutes | `REFYN_CLEANUP_INTERVAL_SECONDS` |

Storage quotas count app-managed file bytes, including candidate writes, metadata and files pending deletion. Disk allocation overhead and ignored verification files are outside the accounting. A failed quota check rejects the candidate while retaining the previous workspace state. No original or active version is evicted to make space. Two requests can upload or parse at once, and body reads have a 30-second deadline. Workbooks are limited to 512 ZIP entries. Source strings are limited to 65,536 characters, headers to 128 printable characters, and preview text to 512 characters plus a truncation indicator.

### Local storage and memory measurements

Windows 11 x64 and Python 3.15.2, one fresh Python process per fixture. Synthetic CSVs used padded identifiers, short decimal strings, a repeated label, and blank cells. The measurement calls the production staging and confirmation services directly, measures Pandas deep memory after parsing, and samples Windows process peak working set after confirmation. The Windows counter covers the whole process since startup, including runtime imports, fixture construction and instrumentation. Times are single observed runs, exclude HTTP, and were measured during local validation.

| Fixture | Source | Snapshot | Total managed files | Pandas deep memory | Baseline / peak working set | Stage and confirm |
|---|---:|---:|---:|---:|---:|---:|
| 10,000 × 12 | 801,528 B | 1,422,034 B | 2,225,444 B | 6,551,585 B | 91,222,016 / 106,807,296 B | 0.665 s |
| 100,000 × 20 | 13,320,136 B | 21,120,954 B | 34,443,518 B | 109,220,137 B | 90,914,816 / 323,850,240 B | 11.797 s |

Ending each measured workspace released all accounted bytes. The 160 MiB workspace budget accommodates both an active and a pending artifact of the tested larger shape, with space for several snapshots before byte quota becomes the limiting factor. The 512 MiB application ceiling constrains aggregate storage across the existing 12-session default, and the 20-version ceiling also bounds metadata for small snapshots. Large strings, Excel parsing and multiple concurrent clients were not benchmarked here. The figures are engineering observations, not throughput or capacity guarantees.

### Parsing and inference

- **CSV** supports comma, semicolon, tab and pipe. Automatic detection examines at most 65,536 characters and warns when multiple delimiters fit or detection is inconclusive. UTF-8 (including its optional BOM) is the default, and a UTF-16 BOM selects UTF-16. Windows-1252 is an explicit fallback. Quoting and row width are validated. Blank fields and text such as NA stay strings. Header selection counts logical records, including multiline quoted fields.
- **XLSX** inventories sheets before selection and counts physical spreadsheet rows for headers. ZIP expansion and selected sheet coordinates are bounded. Openpyxl reads values in read-only mode with external links disabled. Macro-enabled and encrypted workbooks are rejected. Formulas are never executed. Saved results are read where available, and uncached formulas appear as null. Excel display formats, including numeric zero-padding, remain in the original workbook.
- **JSON** accepts UTF-8 arrays of flat record objects. Column order follows first occurrence of keys. Absent fields and explicit null remain distinct in storage and both display as null. Nested values, duplicate keys and NaN/Infinity tokens are rejected. Decimals and integers above JavaScript's safe range display as strings to preserve precision.
- **Type hints** inspect nonempty values across the parsed frame. They recognize integer, decimal, native or true/false boolean, ISO date or datetime, text, categorical, mixed and uncertain. Leading-zero and identifier strings are preserved. Ambiguous numeric dates keep their text representation and generate a warning. The categorical heuristic requires at least eight short text observations, at least two labels, and at most 12 distinct labels or one quarter of observations, whichever is smaller. Logical hints do not change Pandas object storage or perform cleaning. Duplicate (case insensitive after trimming for comparison) or empty headers are rejected. CSV and XLSX users can pick a different header or generate names.

### Synthetic samples

All samples use Python PRNG seed 304 and include a deliberate duplicate. Retail sales (CSV, 241 rows) has empty price text, inconsistent region case and an unusually large quantity. Customer records (JSON, 181 rows) has explicit nulls in spend and postal code, an absent spend field, a literal NA, a segment whitespace and case variant, an ambiguous date, and mixed native boolean and text values. Its other spend values are native numbers. It contains no real names or contact details. Housing prices (CSV, 221 rows) has empty construction-year text, inconsistent neighborhood case and a high sale price. Empty CSV text remains text. Each sample's download serves the same generated bytes used for preview.

## Milestone 05 read paths and profile cache

Overview and Data Explorer use the existing stored snapshot, active-version manifest and anonymous session. The service checks ownership and the requested active version before every cache lookup and validates them again after expensive work. Initial-version column hints come from the original import metadata. Other active versions can infer logical column types from their stored values. This milestone does not create versions or write to snapshots. No exploration request refreshes session idle time.

A process-local LRU holds up to eight profiles keyed by dataset ID and immutable version ID. Each entry contains bounded aggregates and column summaries, never raw rows. Duplicate in-flight profile requests share a calculation. Workspace termination, expiry, replacement and version publication evict affected entries under the store lock. Cache misses use at most one profiling slot, and all expensive read operations together use at most two slots. Other requests can receive a structured busy response and be retried. Uploads have separate concurrency limits.

An unfiltered, unsorted page streams past earlier JSON Lines records and decodes only its page slice. A request with search, typed filtering or sorting still scans the version and materializes one snapshot in memory, then returns at most 100 rows. Requesting a full cell scans until its stable row ID is found and decodes that cell. There is no secondary index, retrieval of older versions in Explorer, or persistent profile cache. Initial-version reads reuse the original logical hints, and cached profiles provide inferred types for other active versions. Full-value and profile responses are bounded by ingestion or summary caps. See [profile definitions](DATA_QUALITY.md) and the [API contract](API_SPEC.md).

### Local profiling measurement

On Windows 11 x64 with Python 3.15.2, NumPy and Pandas from the project lockfile, each fixture ran in a fresh Python process. Synthetic CSVs used padded identifiers, short decimals, blank fields and repeated labels. Timings use a wall clock around production service calls after import and confirmation. The cold profile and each row query are single observations. The cached measurement is the median of 20 subsequent profile calls. The sorted/filtered query uses a numeric threshold and sort on the same column. These timings exclude HTTP, JSON response encoding, rendering and browser time. The process peak covers fixture generation, import, profiling and Explorer together. Local checks and browser verification also ran during measurement.

| CSV dimensions | Source / snapshot | Cold profile | Cached profile | First 25 rows | Filtered + sorted page | Peak process working set |
|---|---:|---:|---:|---:|---:|---:|
| 10,000 × 12 | 801,528 / 1,422,034 B | 840.026 ms | 0.353 ms | 3.232 ms | 323.676 ms | 106,225,664 B |
| 100,000 × 20 | 13,320,136 / 21,120,954 B | 9,554.348 ms | 0.367 ms | 3.628 ms | 2,122.733 ms | 319,115,264 B |

The filtered queries matched 3,991 and 48,434 rows, respectively. These are representative observations, not service-level or production-capacity guarantees. Wide or long-text values, high cardinality, large page offsets and concurrent users may change timing and memory use. Raw measurement files and browser captures are under the Git-ignored `runtime/milestone-05` directory.

## Milestone 06 quality reads

Quality uses the active immutable snapshot and the existing profile summary. A direct cold quality request builds and caches the profile from the same loaded snapshot. When the profile is already cached, quality reuses it and loads the snapshot for evidence and detectors. The ordinary Explorer fast path still reads only its page. Issue-filtered Explorer reads the active snapshot and intersects rows with the assessed membership before applying the existing filters, sort and pagination.

The single expensive profile/quality slot and two shared read slots bound concurrent analytical work. Contending requests can receive READ_BUSY and retry. A separate two-entry LRU stores assessments, rule results, recommendations, bounded examples and one packed bit per source row per detected issue. It stores no full snapshot. Ownership and active-version checks guard cache hits and publication. The existing dataset eviction callback removes profiles and assessments after replacement, expiry, termination or version publication. Cache keys include dataset and version IDs. Rule and issue counts are bounded by the supported column count and fixed detector set. Cold work still materializes a snapshot and scans eligible columns. Process working-set measurements include the runtime, parsed data and allocation overhead, and are local observations rather than capacity guarantees.

Identical concurrent quality requests for the same version share one calculation, with ownership and version checks before joining and before using the result. Requests for different datasets still compete for the shared analytical slot.

### Local measurements

Measured in separate Windows processes with Python 3.15.2. Each run generated a deterministic CSV with an identifier column, constant labels, decimal text and periodic empty strings, staged and confirmed it, then timed a cold quality assessment including profile construction, 20 cache hits and the first 25-row Explorer page. Timings are in-process and exclude network transfer and JSON serialization.

| Rows × columns | Cold quality | Cached median | First Explorer page | Peak process working set | Packed memberships |
|---|---:|---:|---:|---:|---:|
| 10,000 × 20 | 2.27 s | 0.428 ms | 5.47 ms | 111.4 MiB | 20,000 B |
| 40,000 × 40 | 17.74 s | 0.366 ms | 7.31 ms | 260.6 MiB | 160,000 B |

Peak working set includes import and analysis. Packed membership size excludes the assessment, example, recommendation and profile objects. The larger fixture illustrates the cost of cold full-snapshot analysis. These observations do not establish a public deployment limit.

## Milestone 07 transformation infrastructure

The explicit registry in app/transformations/registry.py defines each operation's stable ID, schema version, typed parameter validator, input requirements, effects, warnings and pure snapshot function. An operation receives the base snapshot and its column metadata. It returns an isolated candidate, updated metadata, target names and warnings. The common engine validates shape, names, IDs and alignment. Operations that create or alter rows also pass the cell limits and the snapshot codec. Rename reuses immutable row records and copies just the column definitions. It carries the original logical and storage types forward even when the new name would have influenced inference.

Candidate preparation shares the single analytical slot with profiling and quality and the two read slots with Explorer. It loads the full active snapshot, compares by stable identity and streams a bounded tagged JSON Lines candidate into the existing owner directory. The same byte accounting covers candidates and committed data. Only one transformation preview is pending per workspace. Import and transformation previews share the existing application-wide pending limit. A successful new preview replaces the previous one. A failed generation retains the previous candidate. During generation, another transformation mutation in that workspace receives TRANSFORM_BUSY. The existing writer lease protects a workspace directory during cleanup. Replacement or termination makes unfinished work ineligible for publication and removes its files when the writer exits.

Preview lifetime defaults to 900 seconds through REFYN_TRANSFORM_PREVIEW_TTL_SECONDS and is clipped by the workspace deadlines. Expiry, discard, replacement and successful publication invalidate the candidate. A no-op returns a comparison and no candidate file, and cannot create a version. A recent terminal preview ID can produce a specific consumed, expired, discarded, replaced or invalid response. Older unavailable IDs receive the generic preview error.

Application holds the existing process-wide storage lock. It rechecks ownership, base version, preview lifetime, candidate byte accounting and SHA-256, shape, retained version limits, and space for version metadata and the temporary manifest. It moves the reviewed snapshot within the same runtime, charges no second snapshot copy, and atomically replaces the manifest after writing the version record. On failed publication the original active pointer remains and the reviewed file is moved back when possible. If rollback itself cannot recover the candidate, its next use is rejected. Repeated or concurrent apply requests cannot publish it twice. The process uses its existing cache eviction hook for the affected dataset. The new version persists its column metadata and ordinary Explorer paging reads only the requested rows.

The version record stores the operation identifier and its normalized JSON parameters alongside the input and output version IDs, schema version, operation name and category, target IDs and names at execution time, change counts, warnings and timestamp. Evidence values and executable text are excluded. This is a single-process, local-filesystem design with bounded disk retention. Preview requires space for a full candidate while the original stays on disk. Peak memory includes a decoded base snapshot, comparison indexes, and operation-specific working data. Apply streams integrity checks but holds the storage lock through publication. It does not reread or recompute the candidate values.

### Local transformation measurements

Measured on Windows 11 with Python 3.15.2 in separate local processes using seeded-by-index CSV fixtures with identifier strings, repeating categories, decimal text and empty fields. The fixture was already imported when each timer started. Preview timing includes decoding, validation, comparison and the candidate file write. Apply timing includes streaming verification, metadata, the move and manifest publication. Times exclude HTTP and JSON response serialization.

| CSV fixture | Source bytes | Candidate bytes | Accounted bytes before / pending / applied | Preview | Apply |
|---|---:|---:|---:|---:|---:|
| 10,000 × 20 | 1,329,601 | 2,110,425 | 3,442,565 / 5,552,990 / 5,557,092 | 422.509 ms | 36.110 ms |
| 40,000 × 40 | 10,574,030 | 15,295,634 | 25,873,612 / 41,169,246 / 41,176,164 | 5,024.455 ms | 67.826 ms |

The applied byte increase over the pending state is version and manifest metadata. Both workspaces released all accounted bytes when ended. These single local runs establish observed timings for the fixtures, with no concurrent-load or deployment capacity claim.

## Milestone 08 cleaning integration

The cleaning registry adds typed schemas and pure operation functions to the Milestone 07 engine. Unchanged rows and cells keep their tagged values and identities. Candidate preparation uses the same analytical slot, byte quotas and atomic apply. Computation loads the active snapshot and retains candidate row references plus changed rows. Distinct-value inspection and duplicate grouping use in-memory indexes. Changed text is additionally bounded to 48 MiB per operation to limit expansion before disk serialization, and the configured snapshot and cell limits still apply. Inspection pages may rescan the version and therefore compete for the shared analytical slot.

### Local cleaning measurements

Windows 11 and Python 3.15.2, separate local processes and deterministic synthetic CSV fixtures. Timers started after import and exclude HTTP. Candidate byte counts use the tagged JSON Lines file. Preview time includes decoding, validation, comparison and writing. Apply time includes streaming candidate verification, the move and manifest publication.

| Operation | Fixture | Changed cells | Preview | Apply | Candidate bytes | Accounted bytes after apply |
|---|---:|---:|---:|---:|---:|---:|
| Uppercase a text column | 10,000 × 20 | 10,000 | 366.768 ms | 19.652 ms | 2,110,419 | 5,557,283 |
| Convert empty text to null | 40,000 × 40 | 1,290 | 1,854.661 ms | 29.731 ms | 15,298,208 | 41,178,910 |

Both workspaces released their accounted bytes on termination. Preview materializes the base snapshot and indexes plus changed rows. Duplicate grouping, high-cardinality inspection and exact-rational imputation can require additional memory or compute. These runs measure local fixture behavior and exclude concurrent load.

## Milestone 09 structural execution

Column projection, column reordering, row filtering and sorting generate candidates through the shared transformation engine. Projection preserves row IDs and retained column IDs, values and metadata. Filtering retains complete rows in base order. Sorting performs stable passes from the lowest-priority key to the highest and preserves every row, column and stored value. Forward and backward fill use the resulting committed row order. Comparisons match by ID. A deletion increments the structural counter and leaves retained-cell changes at zero. Order comparisons measure relative position among shared IDs, so positions shifting solely due to deletion do not count as reordering.

Structured filters share Explorer's typed predicates. Committed sorting shares Explorer's typed sorting and adds per-key missing placement. Explorer view requests remain read-only. The common engine validates candidate shape and identities, applies limits and records normalized parameters and summaries with the committed version. The frontend reloads version-bound reads after apply and clears unavailable inspector links.

The default limits are 8 filter conditions and 5 sort keys. Configure them with REFYN_TRANSFORM_FILTER_CONDITIONS and REFYN_TRANSFORM_SORT_KEYS. The schema caps them at 32 and 16 respectively. The existing 64 KiB request ceiling and snapshot, storage, session and concurrency caps still apply. Filtering checks up to one predicate per condition per row with short-circuit evaluation. Sorting makes one stable in-memory pass per key. Preview comparison and snapshot serialization still process the candidate, so local timings depend on row count, width, value types and storage.

## Milestone 10 history storage and reads

The retained version list, active pointer, monotonic version number counter and history revision live in the existing manifest. Undo and redo atomically change the active pointer and revision under the existing lock. They reuse the snapshot files. Version identifiers and numbers survive navigation. A new branch uses the next number even when it removes higher-numbered redo entries from the retained list. Revision checks prevent a stale navigation request from succeeding after an undo/redo round trip.

Applying an approved branch candidate stages its immutable snapshot and record, then publishes the prefix through the active version plus the new version in one manifest replacement. Only successful publication retires files from the former redo branch. Failed deletions stay in storage accounting and are retried. Quotas apply to the retained prefix and new version, and to physical files during staging. Preview, discard and failed publication leave the branch available. The original is always in the retained prefix. Restore original uses the same candidate and commit path with V01 contents and column metadata, so Undo can return to its parent.

Historical reads use the same store lock during file access and version-specific analytical cache keys. History inspection pages snapshot rows. Comparisons read at most two snapshots, reuse the existing quality engine and concurrency slots, and check retention again before responding. The existing bounded caches are preserved across pointer changes and invalidated on version publication, workspace replacement or expiry. Comparisons can return READ_BUSY when profiling or read capacity is occupied. Snapshot, session, storage and version retention limits continue to apply.

## Milestone 11 analytics reads and chart delivery

Analytics uses the existing DatasetReads service for descriptive results and quality-derived outlier metrics. Summary reads can use the immutable version profile cache. Distribution, category, scatter, matrix and time-series computations read the active snapshot, run under the shared analytical slots and recheck the active version before responding. A matrix converts selected columns once per request and computes each unordered pair once. Individual chart responses are bounded and request-specific. Uncached chart data can require a full snapshot scan.

Analytics is a lazy workspace module. Its Plotly.js Cartesian distribution (4.3.1) is pinned independently in the frontend lockfile and loaded only when rendering the first chart. Plot data, statistics and annotations come from the local backend. Plotly is configured with local zoom, pan and reset actions. HTML-style chart labels are escaped, and chart data tables use the shared React presentation components.

## Milestone 12 exports

Exports resolve only versions retained in the owning dataset manifest. Generation uses existing analytical concurrency slots and rechecks retention before responding. Dataset formats use bounded in-memory buffers, including an explicit openpyxl worksheet stream, so generation creates no scratch files. Read paths neither move the active pointer nor consume candidates. The workspace downloads from a local blob and revokes its URL.

HTML uses the existing quality assessment and stable-ID comparison. It escapes dynamic text, includes only aggregate evidence, and uses embedded print CSS and a restrictive content security policy. Workflow reports traverse parent pointers up to the selected version. A restore record remains in lineage and replays by restoring the original state.

Replay packages only a fixed set of Refyn helper modules and serialized workflow data. The original row IDs reconstruct deterministic references by row position. Source and original/selected snapshot SHA-256 fingerprints guard row-bound operations and verify value and order equivalence. The script reuses the exact import parser, operation schema validators and transformation engine. An unavailable operation schema blocks the bundle. User parameters stay JSON data. The bundle contains no source data or internal paths.

## Milestone 13D release configuration

The runtime install uses `backend/requirements.txt`, and the development lock includes it. Replay exports a pinned subset with parser and transformation dependencies. The optional `REFYN_STORAGE_ROOT` selects a private runtime directory, `REFYN_TRUSTED_HOSTS` enforces a host allowlist, and `REFYN_HIDE_API_DOCS=1` disables the schema and interactive docs routes. The release configuration relies on one worker and host-level HTTPS, same-origin routing and ingress controls. [Release checklist](RELEASE_CHECKLIST.md)

## Milestone 14B Render Free preparation

The multi-stage image builds the Vite frontend with Node.js 26.14.0 and runs only Python 3.13, the pinned runtime dependencies and built assets under a non-root UID. One Uvicorn worker listens on Render's port. FastAPI serves the SPA entry for known workspace routes and serves only the build's asset and font directories as static files. API errors retain their normal status and format.

The hosted profile narrows existing quotas and adds bounded API admission, one slot for dataset and transformation work, streaming upload limits and process-wide attempt budgets. Render handles public HTTPS. The worker ignores forwarding headers, validates the public Host and issues Secure session cookies. The runtime directory and lock remain separate from web assets. [Deployment guide](DEPLOYMENT.md)

## Batch 1 shared interpretation and compatibility

value_parsing centralizes text parsers. statistics_core supplies finite-result and percentage conventions independently of the profile service. Type inference adds advisory evidence while preserving the logical schema used by existing operations. Row removal refreshes evidence counts. Profiles and detectors consult the same column policy. Chart reads mask policy matches in an ephemeral snapshot, retaining the source and stored snapshots. Policy edits use the standard candidate, history and replay path.

Conversion, date parsing, category mapping and gap filling record schema 2. Replay accepts their schema 1 records with historical defaults, including plain decimal points. Other unknown schemas fail closed. Replay checks source, original and final snapshot digests and selected schema, allowing absent legacy provenance and unset policy fields. Advisory evidence is excluded from schema equality. The registry has optional fit and Pandas expression callbacks for future implementations. They are inactive in Batch 1. Name binding is resolved before validation. Category and mode selectors can avoid row IDs, while restore and selected-row actions still depend on the original dataset.

## Batch 2 statistical reads

The version-bound Analytics read context uses the existing owner check, concurrency guard, active snapshot and final version check. It creates an analytical mask for ordinary reads. Missingness requests retain physical cells until policy and physical counts have been separated. Simulations allocate temporary numerical arrays for selected columns. No simulated dataset is stored.

analytics/advanced.py implements float64 estimators. Kendall uses sorted tie groups and a Fenwick tree for O(n log n) concordance counting with linear storage. Category associations use sparse counts instead of allocating the Cartesian product of distinct labels. analytics/diagnostics.py computes group diagnostics and candidate comparisons. Transformation service computes impact inside the expensive-work guard before publishing a candidate. The existing engine, snapshot hashes, immutable apply path and exported replay dependencies stay independent of preview analytics.

## Batch 3 preparation

The existing registry exposes group_impute and derive_column. The engine supplies private version and limit context to preparation operations. Generated identities use the first 128 bits of SHA-256 over the base version, source ID and output name. Fitting recomputes learned state on the bound input and rejects mismatched supplied state. Preview, apply, undo and redo use the same candidate and snapshot infrastructure as cleaning. The replay bundle includes the feature, preparation and bounded pattern modules. New primary selectors accept column_name. Secondary selectors still use stable IDs. Custom checks are read-only and portable by column name, outside the transformation log.

Feature generation enforces the configured shape limits, 200,000 generated cells and a 16 MiB generated value budget. One-hot accepts at most 16 categories, ordinal and frequency at most 100. Grouping accepts up to five keys and 10,000 distinct groups. Detailed preview impact retains its 50,000-cell and 80-column guard and now summarizes up to three newly generated columns.

## Refyn Next Batch 4

The pipeline is a composite preview, separate from the registry of individual operations. Each enabled child uses the existing validation, limit checks and execution engine with a deterministic per-step version key. Nested pipelines are unavailable. Intermediates stay in memory. Only the reviewed final snapshot uses candidate storage, quotas, locking, expiry, redo approval and atomic apply. Replaying a pipeline resets its working input to the immutable import. Historical steps before a reset remain in History and the exact bundle. Portable recipes describe the effective sequence after the most recent reset.

Primary, secondary, grouping, sort, projection and filter selectors bind by exact name against each intermediate schema. Only selector positions are translated. Literal text is never interpreted as an identifier. Any missing or duplicate binding, incompatible logical type, unexpected input or unsupported enabled schema blocks preview. The editor estimates widths and propagates renamed and generated names. Refit can change one-hot width, so the preview validates actual outputs and recalculates every downstream step. Raw category labels from statistical previews become combined-frequency ranks in stored evidence.

The editor limits files to 512,000 bytes. Recipes allow 60,000 UTF-8 bytes after normalization, 24 steps, 100 inputs and 12 custom rules. Execution additionally caps cumulative intermediate input cells at eight million. The shared candidate and snapshot budgets still apply. Project evidence is descriptive and never supplies executable instructions. No new dependency, account or durable storage is required.

### Readable Python equivalence contract

The script and nbformat 4.5 notebook target the same input and reproduce supported value-level transformations in order. They use fixed Python handlers and serialized data literals. They never embed the source file. Python 3.13+, pandas and openpyxl for Excel are sufficient to run the script. Use `python workflow.py INPUT OUTPUT.csv`. Notebook users place the source beside the notebook as input.csv, input.json or input.xlsx. Both refuse to overwrite the output.

Current translations cover column rename, drop, select and reorder, duplicate and missing-row removal, text cleaning, missingness policies, portable category mappings, derived features, grouped filling, placeholder conversion, common missing-value fills and case-sensitive text replacement. Conversion, date parsing/formatting, outlier treatment, row filters and sorting require exact replay. Custom fills, selected modes, cases with explicit row references, unsupported replacements and workflows with validation rules block readable downloads. The server checks every enabled operation. The registry coverage test requires a translation or an explicit exclusion.

Readable output is an approximation. CSV is loaded as text and JSON expects an array of flat objects. Null and absent values collapse. Excel inference, dates, Unicode, mixed-type equality and Decimal calculations may differ. Generated features use recorded fits while fill statistics are recomputed. CSV loses types and spreadsheet applications may interpret strings as formulas. Use the separate exact replay bundle to verify input and output fingerprints and preserve typed cells, row identities and ordering.

## Batch 5A workspace storage

An anonymous owner indexes up to eight temporary dataset directories with one active pointer and one shared staging area. Standard data routes resolve only the active dataset. Relations resolve the other input exclusively from the same owner. Manifests retain independent histories. Dataset and version identifiers isolate cached reads. Switching remounts workspace views and cancels pending session reads. Removal and session expiry invalidate affected caches.

Both sources are read under the storage lock. Planning runs outside the lock using the existing import slots. Frequency counts predict row expansion and weighted serialized row lengths predict snapshot bytes without building the output. Publication rechecks ownership, versions, dataset count and storage including manifest and version metadata. Existing per-session and global byte accounting includes staged files, all snapshots, retained history and previews. Accepted results stream into a new directory with fresh row and column IDs. Publication holds the shared storage lock during the write, so large writes can delay other workspace requests. No new service, durable catalog or dependency is required.

## Batch 5B local SQL

DuckDB 2.0.1 is pinned in requirements.in and requirements.txt. The CPython 3.12 stable-ABI wheels on PyPI match CPython 3.13 and 3.15 for win_amd64 and manylinux_2_28_x86_64 (including the Debian Bookworm target). Only Windows x64 with CPython 3.15 was executed in the Batch 5B verification. No Arrow, external editor or additional database storage is needed.

Keep the local server on loopback. Hosted mode omits the SQL routes, direct frontend route and sidebar item. Do not expose the development profile to untrusted clients. Process limits and DuckDB settings do not constitute an OS filesystem or network sandbox for a public service. See [DuckDB security guidance](https://duckdb.org/docs/2.0/operations_manual/securing_duckdb/overview.html).

The gateway in app/api/sql.py takes the session lock, verifies all active versions and copies only server-selected tagged snapshots. The combined input cap is 8 MiB on disk and 500,000 cells. Existing workspace quotas remain in force. At most two workers run per Refyn process and one per session. A worker receives data over stdin, with no workspace paths or credentials in its input. No result files or additional snapshots are stored. Session history is in memory and bounded to ten statements. Versions and the active dataset are checked again before returning results. The UI discards results on edits and switches, checks the catalog on focus and every 15 seconds and validates it again before download.

Each schema or query uses a new interpreter with isolated startup, a restricted environment and explicit dependency directory. On Windows it starts the base interpreter directly to avoid targeting the venv launcher during termination. Windows x64 uses a Job Object with 512 MiB committed process memory and one process. Linux limits virtual address space to 1 GiB and disables core dumps. Other systems fail closed. A 10-second worker communication deadline and explicit cancellation kill and reap the subprocess. Timing includes worker startup, conversion, execution and result formatting.

The worker uses an in-memory database with one DuckDB thread, 96 MB engine memory, zero temporary spill allowance, external access disabled, Python replacement scans disabled and community, unsigned and automatic extension installation/loading disabled. Configuration is locked before parsing supplied SQL. DuckDB statement inspection and recursive checks on its serialized syntax tree restrict relations, CTE scope, expression classes, function names and cast types. Commands, external relations and table functions are rejected. Trusted table names come from dataset IDs. Column identifiers are quoted and cell arrays are bound parameters. Dataset versions in Refyn remain authoritative.
