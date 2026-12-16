# API contract baseline
Prefix /api/v1. JSON except multipart import and file downloads. Pydantic schemas and OpenAPI as source of truth, generate TS types. Same-origin session cookie and CSRF on mutations; never authorize based solely on dataset IDs. Every dataset-scoped request checks ownership. Explicit version IDs for reads where needed; active version returned in metadata. JSON missing/nonfinite values represented as null with appropriate reason metadata.

| Method | Route | Contract |
|---|---|---|
| POST | /sessions | create or reuse an anonymous import session and return the active dataset or null |
| GET | /sessions/current | return the active dataset for this session or null |
| DELETE | /sessions/current | invalidate and clean session |
| POST | /datasets/import/preview | multipart file + options; staged import ID, sheet/schema/row preview and warnings |
| PATCH | /datasets/import/preview/{staged_id} | reparse the original source with full import settings |
| DELETE | /datasets/import/preview/{staged_id} | discard the staged import |
| POST | /datasets/import/confirm | confirm the reviewed staged revision and return dataset/initial version metadata |
| GET | /datasets/samples | available sample descriptors |
| POST | /datasets/samples/{sample_id} | stage a synthetic sample through the parser for its declared format |
| GET | /datasets/samples/{sample_id}/download | download the synthetic CSV or JSON used for staging |
| GET | /datasets/{id} | Milestone 04 owner-only metadata for the current dataset |
| DELETE | /datasets/{id} | future dataset-only deletion; use session termination for workspace cleanup |
| GET | /datasets/{id}/rows | Milestone 05 paging, projection, optional sort, and row IDs |
| POST | /datasets/{id}/rows/query | Milestone 05 read-only paging, projection, sort, search, and filter |
| GET | /datasets/{id}/rows/{row_id}/cells/{column_id} | Milestone 05 one full stored cell |
| GET | /datasets/{id}/profile | Milestone 05 dataset and column summaries |
| GET | /datasets/{id}/profile/columns/{column_id} | Milestone 05 detailed column profile |
| GET | /datasets/{id}/quality | score, dimensions, findings, evidence and methodology |
| GET | /datasets/{id}/recommendations | compatible suggestions |
| PATCH | /datasets/{id}/quality/reviews | version-scoped issue review/accept status, not a data mutation |
| POST | /transformations/preview | dataset_id, version_id, operation, parameters; preview_id, impact, warnings, changed rows |
| POST | /transformations/apply | Milestone 07 publishes a reviewed preview using dataset_id, version_id and preview_id |
| POST | /transformations/discard | dataset_id, preview_id; invalidate candidate |
| GET | /datasets/{id}/history | active version, available versions, operation records |
| POST | /datasets/{id}/undo | expected_version_id; restored metadata |
| POST | /datasets/{id}/redo | expected_version_id; restored metadata |
| POST | /datasets/{id}/restore | expected_version_id, target_version_id; restored metadata |
| GET | /datasets/{id}/compare | from_version_id, to_version_id; structural/quality/statistical differences |
| POST | /analytics/statistics | dataset/version, selected columns and analytical filters |
| POST | /analytics/charts | dataset/version, chart type, columns, aggregation, filters; chart data and sampling metadata |
| POST | /analytics/correlation | dataset/version, selected columns; pairwise r/count/reasons |
| POST | /analytics/insights | dataset/version; rule evidence and explanations |
| POST | /exports/dataset | dataset/version, format, safe name, format options; download |
| POST | /exports/report | dataset/version; printable escaped HTML |
| POST | /exports/script | dataset/version, output format/options; Python text/download |
| GET | /health | 200 with {"status":"ok"}; no session required |

Example preview request: {"dataset_id":"d1","version_id":"v3","operation":"fill_missing","parameters":{"column_id":"c1","method":"median"}}. Response includes base_version_id, preview_id, expires_at, impact {affected_cells,rows_removed,replacement_value,missing_before,missing_after}, bounded changed-row preview and warnings. Apply must use valid candidate bound to session/base version, never trust client-provided impact. Require idempotency key for apply and other retry-sensitive mutations; return prior result for same key/payload, conflict for different payload.

Errors: consistent envelope {"error":{"code":"STALE_VERSION","message":"...","details":{}}}; 400 invalid request, 401 missing/expired session, 403 CSRF, 404 unavailable/not owned resource (avoid enumeration), 409 conflict/stale version, 413 size/resource cap where appropriate, 415 unsupported format, 422 invalid params/parse, 429 rate limit, 500 sanitized internal error. Exact schema fields, status choices and endpoint naming remain provisional until implementation; tests and generated types must match actual OpenAPI. Protect staged imports/previews and enforce TTL. No sensitive values in errors/logs.

## Implemented in Milestone 03

Health and the import operations below are implemented. Remaining rows in the planning table describe later milestones. FastAPI OpenAPI documents the Pydantic schemas. The frontend contract is in `frontend/src/api/imports.ts`.

1. Send `POST /sessions` to obtain a random HttpOnly, SameSite=Strict cookie (Secure under HTTPS). The response contains `dataset` (null or Dataset). Milestone 04 adds the session fields below. `GET /sessions/current` reads them without creating a session.
2. Send `POST /datasets/import/preview` with multipart `file` and optional `options` JSON string, or use `POST /datasets/samples/{sample_id}`. The Preview response includes `staged_import_id`, `revision`, `expires_at`, `filename`, `format`, `sheets`, applied `options`, `dataset` (summary or null), `rows` and `replacing`. Rows are arrays in column order. A workbook without a selected sheet returns the sheet list and no parsed rows.
3. Send full ImportOptions JSON to `PATCH /datasets/import/preview/{staged_id}`. Fields are nullable `delimiter` (comma, semicolon, tab or pipe), `encoding` (`utf-8-sig`, `utf-16` or `cp1252`), `header_row` (one-based 1–100, null generates names), and `sheet` (worksheet name). Omitted fields default to null except `header_row` (1). JSON derives headers from keys. A successful reparse issues a new revision. A failed reparse preserves the staged preview.
4. Send `{"staged_import_id":"…","revision":"…","replace":false}` to `POST /datasets/import/confirm`. Replacement requires `replace:true` and the same active dataset and version observed by the preview. Repeating the last successful confirmation returns the same Dataset while it is active. Dataset contains the summary plus `id`, `initial_version_id` and `expires_at`. The summary contains filename, format, byte size, row and column counts, named columns with logical and Pandas storage types, configuration and warnings.
5. `DELETE /datasets/import/preview/{staged_id}` returns 204 and leaves the active dataset alone. With a valid session, foreign, expired and unknown staged IDs share a 404 response. Server paths are private.

Mutations require `X-Refyn-Import: 1`. Refyn rejects cross-site browser mutations and does not grant CORS. Errors use `{"error":{"code":"…","message":"…","details":{}}}`. Status codes include 400 invalid multipart, 401 missing or expired import session, 403 missing mutation protection, 404 unavailable preview, 409 stale revision or unapproved replacement, 413 resource limits, 415 unsupported format or content type, 422 invalid data or settings, 429 capacity and 500 temporary storage failure.

## Milestone 04 extensions

- **`POST /sessions` and `GET /sessions/current`** retain `dataset`. Both include `status` (`none`, `active`, `expired`) and `session` (null or `created_at`, `last_activity_at`, `idle_expires_at`, `absolute_expires_at`). `none` means no cookie on a passive read. A stale cookie returns `expired` with null dataset and session, including after a server restart. POST reuses a valid session and refreshes idle time or creates a new cookie for a stale one. GET does not refresh it.
- **`DELETE /sessions/current`** requires the existing mutation header and returns 204. It is idempotent, clears the cookie, invalidates the session, and removes its temporary uploads, snapshots and pending preview when no operation is using them.
- **Dataset metadata** retains `initial_version_id` and `expires_at`. The latter is the effective session expiry. `original_version` and `active_version` include public version ID, `number` (such as V01), `parent_version_id`, creation time, and dimensions. The other summary fields describe the original import. **`GET /datasets/{id}`** returns the same metadata only for the owning valid session. No public endpoint modifies snapshots or exposes row IDs, column IDs, session credentials, stored values or internal paths.
- For requests requiring an existing workspace, missing credentials use 401 `SESSION_REQUIRED` and stale credentials use 401 `SESSION_EXPIRED`. With valid credentials, foreign dataset/preview IDs share the same 404 as unknown IDs. Storage ceilings return 413 `SESSION_STORAGE_LIMIT`, `APP_STORAGE_LIMIT` or `SNAPSHOT_LIMIT`. Capacity safeguards can return 429 `SESSION_LIMIT`, `PREVIEW_LIMIT` or `IMPORT_BUSY`. A stale replacement returns 409 `STALE_IMPORT`. Error envelopes are unchanged.
- Cookies are HttpOnly and SameSite=Strict. HTTPS requests use Secure automatically. Set `REFYN_SECURE_COOKIE=1` for HTTPS deployments behind a proxy if the app does not receive the external scheme. Send requests same-origin with `X-Refyn-Import: 1` for mutations. Uploaded content remains on the Refyn server and normal filesystem deletion is used.

## Milestone 05 read endpoints

All paths use the `/api/v1` prefix and require the owning session cookie. Reads do not refresh its idle deadline. Every request requires `version_id` (query string for GET, body for POST). This milestone exposes the current active version. An outdated version ID returns 409 `STALE_VERSION`; an expired session returns 401, and absent or foreign datasets return 404. Malformed inputs return structured 422 errors. Busy reads can return 429 `READ_BUSY`. Responses set `Cache-Control: no-store`.

- **`GET /datasets/{id}/profile`** returns dataset ID, filename, version, source and snapshot byte sizes, row/column/cell counts, missing and non-missing counts, missing percentage, duplicate excess, duplicate groups, rows in those groups, logical type distribution, and column summaries. Each summary includes a stable column ID, logical/storage types, missing and non-missing counts, exact distinct count, uniqueness, completeness, missing-like text and non-finite counts.
- **`GET /datasets/{id}/profile/columns/{column_id}`** returns a column summary, the top 10 values with counts and percentages (plus remaining observations and distinct values), and relevant numerical, text-length, or temporal summaries. Numerical and calendar bins contain labels and counts. Numerical bins include endpoints. Unavailable statistics are null and may include a note. Mode output is capped at 10 with the full tie count.
- **`GET /datasets/{id}/rows`** accepts `page` (one-based), `page_size` (25, 50, or 100), an optional repeated `columns` parameter with stable IDs, optional `sort_column` and `direction` (`asc` or `desc`). An out-of-range page returns an empty list.
- **`POST /datasets/{id}/rows/query`** uses the same fields in bounded JSON. It also accepts a `search` string and one filter using `filter_column`, `operator`, and, where required, `value`. Operators are `equals`, `not_equals`, `contains`, `greater_than`, `less_than`, `is_missing`, and `is_not_missing`. Search and filter text are limited to 128 characters each. Search and filters are in the body to keep dataset text out of access-log URLs. The request does not change the dataset or session.
- **Rows responses** include dataset/version IDs, pagination, total and matching rows, the full column schema, projected columns, and rows as stable row IDs with ordered cell arrays. A display value has a `kind`, nullable `text`, and `truncated` flag. Kinds distinguish absent fields, null, empty text, whitespace-only text, non-finite values, and ordinary stored types. The table shows at most 160 characters per cell. **`GET /datasets/{id}/rows/{row_id}/cells/{column_id}`** retrieves one complete stored value for the same version, bounded by the ingestion cell limit.

Search is case-insensitive substring matching over stored display text in all columns, including hidden ones. Filters and sorting use logical types where available. Numerical comparisons use finite Decimal values, while date and datetime filters require ISO inputs and compare only compatible timezone-awareness groups. Boolean filters use true/false. Text equality is exact and case-sensitive; Contains is case-insensitive over stored display text for text-like or mixed columns. Equality on mixed columns compares string cells. Incompatible and missing values do not match value comparisons, including Not equals. Sorts are stable; valid values come first, then invalid representations and actual missing values in source order. Offset-free dates/times sort before offset-aware timestamps, with separate chronology inside each group. Other types sort by storage kind and case-folded text, with original text breaking case ties.

Sample descriptors include `id`, `name`, `filename`, `format` and `synthetic`. The download returns the correct file extension and media type for each descriptor.

## Milestone 06 quality endpoints

All requests below are owner-only reads under /api/v1. Supply the active version_id in the query string. Session, stale-version, request-validation, concurrency and cache-control behavior follows the Milestone 05 reads.

| GET path | Response |
|---|---|
| /datasets/{id}/quality | Dataset and version IDs, methodology version, unrounded score or null, dimensions with numerator, denominator, original and effective weights, rules, exclusions and unavailable reasons, column schema, missing and duplicate summaries, and aggregated issues |
| /datasets/{id}/quality/issues/{issue_id} | Issue summary, up to 10 examples ordered by position in that version, with one-based positions, stable row IDs and display values, and related advisory recommendations |
| /datasets/{id}/quality/outliers?method=iqr or zscore | Method, threshold, column ID, finite and excluded counts, flagged count and percentage, bounds, unavailable reason, and evidence issue ID when flags exist |
| /datasets/{id}/recommendations | Recommendations with issue ID, scope, estimated affected count, action family, rationale, preconditions, risks and alternatives |

Issues expose stable version-specific IDs, category, subtype, scope, affected and applicable counts, nullable percentage, severity, rule, explanation, score participation and recommendation IDs. Examples use the Explorer display representation and include at most eight columns for dataset-wide findings. Duplicate issue prevalence counts excess rows, while evidence and Explorer include all members of exact duplicate groups.

The existing POST /datasets/{id}/rows/query accepts an optional issue_id in its JSON body alongside version_id. It intersects exact issue membership with current search and column filters, then sorts and paginates. total_rows remains the full version size. Unknown issue IDs on either route return 404 ISSUE_NOT_FOUND. Evidence never contains a full unbounded dataset. Review-status updates remain a future API item.

## Milestone 07 transformation endpoints

All paths below are under /api/v1/transformations. GET requests take dataset_id and version_id query parameters. POST requests accept bounded JSON, the owner cookie and X-Refyn-Import: 1. The supplied version must be active. Responses use Cache-Control: no-store.

| Method and path | Behavior |
|---|---|
| GET /operations | Registry entries, operation parameter schemas and the active column IDs and types |
| GET /preview | The current version-bound preview, or JSON null |
| POST /preview | Body contains dataset_id, version_id, operation and parameters. Returns a computed preview, replacing any previous preview on success. |
| POST /apply | Body contains dataset_id, version_id and preview_id. Publishes the reviewed candidate and returns preview_id and the refreshed dataset. |
| POST /discard | Same body as apply. Returns 204. Repeating the most recent discard for the same active version returns 204. |

Rename uses operation rename_column and parameters column_id and new_name. Names follow existing import rules of 1–128 printable characters with at least one non-whitespace character. Uniqueness uses trimmed case-folded comparison. The submitted spelling and outer printable spaces are preserved. Rename to the exact current name is a no-op. Apply accepts only the stored preview ID and its dataset and base version, with no operation parameters. Transformed version metadata includes column_schema. Dataset-level import summary fields continue to describe the original.

A preview includes the operation, normalized parameters, base version, candidate dimensions, counts, warnings, evidence, lifetime and has_changes. Counts match rows and columns by stable ID. Added or removed rows and columns are separate counts. Modified cells compare type-aware stored values only where both row and column survive. Renames and logical type changes are column effects. A row or column order change requires a relative-order change among shared IDs. Affected counts are unions of the associated changes without double counting. Up to 12 examples provide structural, ordering or cell evidence using display-safe values. Row and column order evidence uses version positions.

Errors include 422 UNKNOWN_OPERATION, INVALID_PARAMETERS, INVALID_TARGET, INVALID_COLUMN_NAME and DUPLICATE_COLUMN_NAME, 409 STALE_VERSION, PREVIEW_EXPIRED, PREVIEW_DISCARDED, PREVIEW_REPLACED, PREVIEW_CONSUMED, NO_CHANGES, TRANSFORM_BUSY and CANDIDATE_INVALID, and 404 PREVIEW_NOT_FOUND or DATASET_NOT_FOUND. Existing session, storage, analytical capacity and version limits still apply. Once a preview is consumed it cannot be applied again.

## Milestone 08 cleaning operations

Clean uses the same operation catalogue and preview, apply and discard requests as Transform. The catalogue returns each operation's JSON parameter schema. Cleaning previews include an operation-specific summary alongside shared change counts. Evidence includes version row positions where available, bounded at 12 items. Duplicate comparison examples can compare a removed row's value with the retained row's value. Incompatible conversion examples are labeled separately and may include a display-safe reason. Removed outlier rows include the targeted stored value and may include an identifier-column context value. Row IDs and positions refer to the reviewed base version. Applied version records retain the operation-specific summary. Transformation JSON requests are limited to 64 KiB.

| Operation | Required parameters and options |
|---|---|
| fill_missing | column_id, method mean/median/mode/custom/forward/backward. Optional allow_rounding for calculated numerical values, mode_row_id for a tied mode, or replacement for custom. |
| remove_missing_rows | column_ids, match any/all |
| convert_placeholders | column_id, match empty/whitespace/literal. Literal requires value. Optional case_sensitive defaults to true. |
| remove_duplicates | scope full/selected, keep first/last, column_ids for selected scope |
| treat_outliers | column_id, method iqr/zscore, treatment remove/cap/replace, scope selected/all. Selected requires row_ids. Replace requires a numerical replacement. |
| clean_text | column_id, method trim/normalize_whitespace/lower/upper/title |
| find_replace | column_id, method exact/substring, source, replacement, optional case_sensitive |
| map_categories | column_id, mappings with source_row_id and a text target |
| convert_type | column_id, target integer/decimal/text/boolean/date/datetime, failures reject/preserve/null. Optional allow_identifier_loss and boolean_tokens true_false/extended. |
| parse_format_date | column_id, method parse_date/parse_datetime/format_text, format iso/dmy/mdy, failures reject/preserve/null. Optional allow_time_loss. |

Typed value inputs accept kind text/number/boolean/null and a string value. Integer tokens become stored integers and number tokens with a decimal point or exponent become Decimal. Boolean input accepts true/false. An explicit null takes an empty value. Exact matching uses stored type-aware equality. Absent fields remain distinct from explicit null.

GET /api/v1/transformations/values accepts dataset_id, version_id, column_id, kind and page. Kinds categories, mode, iqr and zscore return stored text categories with frequencies, the most frequent present values with frequencies, or actual flagged observations respectively. Each deterministic source-ordered page includes up to 25 values and stable row IDs. All reads require session ownership and the active version. The server revalidates selections when generating a preview. An unavailable assessment supplies a reason.

A default conversion rejection returns a non-applicable preview with offending examples and counts. Its candidate equals the base. Preserve keeps incompatible values. Null converts incompatible values to explicit null only under that chosen policy. Applying a blocked or unchanged preview returns NO_CHANGES.

## Milestone 09 structural transformations

All structural operations use the existing common transformation endpoints. The catalogue adds an optional presentation group and a limits object with the server's current filter_conditions and sort_keys caps. The schema version for these operations is 1.

| Operation | Parameters |
|---|---|
| rename_column | column_id, new_name |
| drop_columns | column_ids containing one or more distinct active IDs. At least one column must survive. |
| select_columns | Nonempty column_ids containing distinct active IDs. The candidate keeps the base relative order. |
| reorder_columns | column_ids in the desired order, with every active ID appearing exactly once. |
| filter_rows | conditions containing column_id, operator and a string value for value comparisons. Omit value for missing checks. combine is and/or. action is keep/remove. |
| sort_rows | keys in priority order. Each key has a unique column_id, direction asc/desc and missing first/last. |

Filter operators are equals, not_equals, contains, greater_than, greater_or_equal, less_than, less_or_equal, is_missing and is_not_missing. Range comparisons support numeric and temporal columns. Boolean equality accepts true or false. Numeric comparison uses finite Decimal conversion. Temporal comparisons use ISO values and require matching timezone awareness. Text and mixed-column equality compares stored strings with case sensitivity. Contains is a case-insensitive substring match over text representations in text-like and mixed columns. Missing or incompatible cells fail value comparisons, including not_equals. Explicit nulls and absent fields both match is_missing. Empty strings, whitespace and literal placeholders remain present. Value input is limited to 128 characters. Empty strings can be used for equality on text-like columns. Contains requires a nonempty input.

A row matches AND when all conditions match, and OR when any condition matches. Keep retains matches, while remove retains the complement. Surviving rows keep their relative order. Zero-row results are supported and quality reports a null score where no dimension applies.

Sort compares finite numerical values numerically and booleans as false then true in ascending order. Dates and datetimes use chronological comparisons. Offset-free values precede offset-aware values, with the requested direction applied within each group. Incompatible typed values, including non-finite numbers and ambiguous dates, follow valid typed values. For text-like and mixed columns the ordering key is the stored type name, case-folded rendered text, then the original rendered text. Missing placement groups explicit nulls and absent fields together independently of direction. The keys break ties in priority order, then tied rows keep their original relative order.

Preview summaries include column layout with names, logical types and positions for projection and reorder, condition and match counts for filters, and key priorities and moved-row counts for sorts. Structural and ordering effects leave the modified_cells count at zero. Unchanged operations are reviewed as no-ops. Removed-row and row-order evidence is bounded to the existing 12-example limit.

## Milestone 10 history

History endpoints are scoped to the owning active dataset under /api/v1/datasets/{dataset_id}/history. Read responses use Cache-Control: no-store and do not extend the session. Version IDs are resolved against the manifest before opening snapshot or record files.

| Request | Behavior |
|---|---|
| GET /history | Dataset metadata and retained versions ordered from original to newest. Dataset metadata includes history_revision, can_undo and can_redo. |
| GET /history/versions/{version_id} | Saved operation record, including its original normalized parameters, targets, changes, warning messages and input/output version IDs. |
| GET /history/versions/{version_id}/rows?page=1 | Up to 25 rows in the selected version's committed order, with the same typed display representation used by Explorer. |
| GET /history/comparison | Optional before and after version IDs default to original and active. Returns per-version dataset and quality metrics, structural differences, up to 12 examples and a quality coverage flag. |
| POST /history/undo or /history/redo | Requires the mutation header and a JSON body with dataset_id, expected version_id and history_revision. Returns the authoritative dataset. |

If navigation encounters a pending transformation, it returns 409 PENDING_PREVIEW with details.preview_id. Repeat with discard_preview_id naming that exact candidate only after confirmation. A replaced, expired or discarded candidate requires reviewing the current state. Navigation publishes the pointer first, then clears the confirmed candidate. Navigation can also return HISTORY_BOUNDARY, STALE_VERSION, STALE_HISTORY, PREVIEW_CHANGED or TRANSFORM_BUSY. Unretained or unknown versions return VERSION_NOT_FOUND.

Restore original uses the shared transformation preview endpoint with operation restore_original and empty parameters. The server resolves the original version and records its ID as source_version_id. Apply and Discard use the existing preview lifecycle. Previews now include redo_versions. If nonzero, apply requires approve_redo_discard:true on that candidate, otherwise it returns REDO_APPROVAL_REQUIRED. Approval is checked against the preview and manifest revision.

Comparison counts use stable row and column IDs. Modified cells are restricted to retained row/column pairs with different type-aware stored values. Order changes measure relative positions among retained identities. Quality opportunities are the existing rule denominators. Confirmed issue counts count score-contributing finding groups. Score differences are after minus before in percentage points and are null if a score is unavailable.

## Milestone 11 analytics

The following GET routes are under /api/v1/datasets/{dataset_id}/analytics. Supply version_id on every request. Analytics requires the owner cookie and the confirmed active version. Reads use Cache-Control: no-store, preserve the session idle deadline and never create versions.

| Route | Query fields beyond version_id | Response fields beyond dataset_id and version_id |
|---|---|---|
| /summary | None | total_rows, profiled columns with numerical, categorical and temporal summaries, and limits |
| /distribution | column_id, bins (default 16, range 1–100) | column, coverage, bins with lower/upper boundaries and counts, and box quartiles, fences, whiskers, flagged count, examples and reason |
| /categories | column_id, top (default 10, range 1–30), order (frequency/asc/desc), include_missing (default false) | column, total, distinct, missing, denominator, omitted_distinct, and category records with kind, display value, count and percent |
| /scatter | x, y, optional group and limit | X/Y schema, optional group column, coverage, plotted points with committed row positions and optional group indexes, group counts and sampled flag |
| /correlation | Repeated column_ids with at least two distinct IDs | selected columns and a square cells matrix. Each cell has coefficient, pairs and unavailable reason. |
| /time-series | date_column, measure when required, interval (daily/weekly/monthly/yearly), aggregation (count/sum/mean/median/min/max) | selected schema, date and eligible-date measure coverage, timezone convention, period starts, date row counts, eligible observation counts, values, gap markers and unavailable period count |
| /insights | None | bounded items with rule, observation, columns, evidence and limitation, plus the number of numerical columns screened for relationships and omitted insight count |

Coverage separates total, valid, missing and incompatible observations. Scatter classifies an incomplete pair as missing when either cell is null or absent. Remaining rejected pairs are incompatible. Category records distinguish stored values, aggregated Other and combined actual missing values. Percentages use present observations or all rows if missing is included. The top categories are selected by frequency before applying category ordering. Scatter group counts refer to all eligible pairs and have at most eight named categories plus Other and Missing.

Defaults are 5,000 displayed scatter points and eight numerical matrix columns. Configure these with REFYN_ANALYTICS_SCATTER_POINTS and REFYN_ANALYTICS_MATRIX_COLUMNS. Hard bounds are 5,000 points and 16 matrix columns. Box examples are capped at 50, time series at 1,000 observed periods, and insights at 40. Profiling modes list at most ten tied values and include the complete tie count. A missing coefficient or result uses JSON null. All numbers are finite when present.

A stale active version returns 409 STALE_VERSION. Foreign or unavailable datasets and missing columns return 404. Invalid inputs and incompatible columns use 422, including MATRIX_LIMIT, SCATTER_LIMIT, SERIES_MEASURE, MIXED_TIMEZONES and PERIOD_LIMIT where applicable. The shared analytical concurrency limiter can return 429 READ_BUSY.

## Milestone 12 export API

All GET endpoints are under /api/v1/datasets/{dataset_id}/exports. Supply an optional version_id for a retained snapshot. Omission selects the active version when the request starts. The owner session is required. Requirements apply equally to active and historical export.

| Suffix | Options and response |
|---|---|
| (none) | Selected dataset and retained options, quality score, fidelity warnings, artifact and Excel limits, replay availability |
| /data | format=csv/xlsx/json. CSV accepts delimiter (comma, semicolon or tab), headers (default true) and bom (default false). JSON accepts pretty (default false). |
| /quality-report | Standalone HTML attachment with print CSS, quality findings, methodology, version comparison and operation summaries. |
| /history | JSON schema version 1 with selected lineage, import settings and operation records. |
| /replay | ZIP with Python entry point, allowlisted parser and transformation modules, workflow JSON and pinned requirements. |

Downloads carry Content-Disposition attachment, version-based safe filenames, X-Refyn-Version, Cache-Control no-store and format-appropriate Content-Type. The artifact and workbook intermediate XML caps are 32 MiB. Workbooks allow 200,000 cells including headers. Responses can return EXPORT_LIMIT, XLSX_TEXT_LIMIT, EXPORT_OPTIONS or REPLAY_UNSUPPORTED in addition to normal ownership, session, retention and read-capacity errors.

CSV is UTF-8 with optional BOM, CRLF records and standard delimiter quoting. Actual nulls, absent fields and empty strings share an empty field. Text and headers with spreadsheet formula prefixes, including whitespace and control-character bypasses, receive an apostrophe. Native negative numbers retain their sign. There is no raw formula-compatible override.

Excel writes strings as literal text, including formula-like values and leading-zero identifiers. Exact numerics outside the safe 15-digit range use text. Offset-aware timestamps, sub-millisecond datetimes and unsupported dates use text. XML-illegal characters use visible Unicode escapes. Nulls, absent fields and empty text can appear blank. JSON omits absent keys and preserves explicit null, empty text, Boolean values and UTF-8. Decimal tokens bypass binary64 conversion. Temporal and non-finite values are strings. JSON readers may coerce precise numbers, and an empty array has no separate schema.

## Batch 1 additions

Existing routes and ownership checks are unchanged. Column metadata adds type_source (inferred or confirmed), nullable type_evidence and nullable missing_policy. Evidence includes dominant_type, role, valid, missing, incompatible, ambiguous, parse_success_rate, exceptions, suggested_formats, suggested_locales and currency_symbols. Profiles expose physical_missing and policy_missing by column. Dataset profiles, quality and history quality comparisons expose physical_missing_cells and policy_missing_cells. Their sum is missing_cells.

The existing preview envelope accepts an exact column_name instead of column_id for operations with one column_id field. It must resolve uniquely on the requested version. Normalized history stores the resolved ID. Registry portability is column_bound, conditional or dataset_bound. The following examples are parameters inside that envelope.

- set_missing_policy accepts `{"column_name":"status","policy":{"empty":true,"whitespace":false,"tokens":["NA"]}}`. Up to 20 distinct nonblank tokens of at most 128 characters are supported. An empty policy object clears the policy. Applying a changed policy creates a version even with zero changed cells.
- convert_type supports numeric_locale (plain, en_US, de_DE, fr_FR), currency ($, EUR symbol, GBP symbol, yen symbol or rupee symbol), percent (reject, fraction or points), accounting and boolean_tokens (true_false, extended or extended_v2). Omitted locale accepts unambiguous plain numbers. Extended v2 adds y/n and on/off to true/false, yes/no and 1/0.
- parse_format_date accepts flexible_date with parse_date and format iso, dmy or mdy. Local separators can be slash, dot or hyphen, consistent within a value. Strict legacy parsing remains the default.
- map_categories accepts source_text instead of source_row_id per mapping. fill_missing with method mode accepts mode_value instead of mode_row_id. Copy the opaque selector string from inspection unchanged. Long values without selectors retain row references. Selected outlier rows remain version-specific.

## Batch 2 analytical reads

GET endpoints under /api/v1/datasets/{dataset_id}/analytics require version_id and the owning session. Column parameters are stable IDs. Responses include dataset_id and version_id. Undefined measures are null.

| Path | Additional query | Returned evidence |
|---|---|---|
| /correlation | Repeated column_ids and optional method pearson (default), spearman, kendall or covariance | Symmetric cells with coefficient, pairs, excluded, reason and optional Pearson interval. Covariance uses the coefficient field in product units. Kendall allows at most four columns subject to the configured matrix limit. |
| /association | x, y and method cramer or eta | value, complete pairs, excluded rows and X groups. X is categorical, text or boolean. Y is categorical for cramer and numerical for eta. |
| /robust | column | stats including MAD, IQR, trimmed and winsorized means, adjusted moments and modified Z flags |
| /missingness | column and optional distinct numerical measure | rates, rows, names, off-diagonal matrix counts, patterns, groups and standardized difference |
| /sensitivity | distinct numerical x and y | scenarios, distributions, shared bins and baseline excluded count |

Transformation preview responses add impact, a list of metric, before and after records. Empty lists indicate no measured changes for a no-op. Detailed impact is capped at 50,000 cells and 80 columns on both sides. Over-limit responses include a limit message. Normal preview evidence remains available.

## Batch 3 additions

Under the existing /api/v1 prefix, the active session and version are required.

- GET /datasets/{dataset_id}/quality/clusters accepts version_id, column_id and threshold (0.6 to 1, default 0.85). Submit approved source_text and target pairs through map_categories.
- POST /datasets/{dataset_id}/quality/validate?version_id=...&page=1 accepts a JSON rule up to 32 KiB with X-Refyn-Import set to 1. Example body is `{"schema_version":1,"column":"amount","kind":"range","low":"0"}`. Kinds are required, range, allowed, unique, type, length, pattern, date and compare. Results include the rule, checked, skipped, violations and up to 25 evidence rows per page.
- POST rows/query accepts highlight=true for active row flags keyed by column ID. Physical and policy gaps take precedence over the first matching single-column finding. Column summaries expose readiness. Quality issues expose priority separately from severity.
- Transformation registry schema version 1 adds group_impute and derive_column. Example parameters are `{"column_name":"amount","name":"amount_z","method":"standard","allow_rounding":true}`. For a group fill specify groups as column IDs, method, minimum, fallback (leave/global/reject), missing_keys (leave/include/fallback) and an optional indicator name. The operation catalog supplies the complete parameter schemas.

## Refyn Next Batch 4

The following endpoints use the existing /api/v1/transformations prefix and session ownership.

- GET /workflow?dataset_id=...&version_id=... returns a project and unsupported translation reasons. The optional artifact parameter accepts project, script or notebook. Supported code downloads return content. Unsupported translations return 422.
- POST /compatibility uses the preview envelope with operation pipeline and parameters containing a recipe or project. Send X-Refyn-Import set to 1. The result contains a normalized recipe, errors, warnings, estimated columns, rows_at_most and lineage. Compatibility is read-only. Projects use project_version 1 with recipe and evidence. There is no automatic column guessing.
- POST /preview with operation pipeline and the normalized recipe builds a candidate after rechecking compatibility. Apply or discard it with the existing version-bound endpoints. A successful pipeline adds one history version. The record includes impact, step evidence, generated columns, fitted parameters and validation counts where available.

Example recipe for a one-column synthetic input

```json
{
  "schema_version": 1,
  "inputs": [{"name":"price","logical_type":"decimal","role":"measure","missing":0}],
  "bindings": {"price":"amount"},
  "steps": [
    {"operation":"rename_column","schema_version":1,"enabled":true,"parameters":{"column_id":"price","new_name":"unit_price"}}
  ],
  "rules": [{"column":"unit_price","kind":"range","low":"0"}]
}
```

Selectors inside the portable format carry names even when the key is column_id. A step may set fit to reuse or refit. The default is refit. Explicit row references are dataset-bound and must be removed or disabled.

## Batch 5A dataset management and relations

All paths below are relative to /api/v1. Use the workspace cookie and X-Refyn-Import header with value 1 on POST. Import confirmation accepts add=true to retain the prior dataset. The existing replace=true confirmation still replaces the staged target. The two flags are mutually exclusive.

- GET /catalog lists owned id, display name, active version, rows and ordered column names.
- POST /catalog accepts action (switch, rename or remove), left (current dataset ID), left_version and target (dataset ID). Rename requires name. Removal requires confirm=true. Rename and remove target the current dataset. Success returns 204. Refresh /sessions/current after mutations.
- POST /relations accepts the following JSON shape. Supply actual identifiers from /catalog. A read-only review returns rows, columns, encoded snapshot bytes, compatibility and blocking issues. Joins also return left/right statistics, cardinality and expansion. Send the same body with apply=true to authorize creation. The server repeats validation and planning before writing and returns the new active dataset. Stale versions fail with 409. Invalid mappings and incompatible or oversized creations fail with 422.

~~~json
{"left":"datasetA","left_version":"versionA","right":"datasetB","right_version":"versionB","kind":"full","pairs":[[0,1],[2,0]],"name":"Orders and returns","apply":false}
~~~

Use inner, left, right, full or append. Each pair contains zero-based left and right column positions within the named snapshots. Columns may appear once per side. Append requires a complete one-to-one mapping and emits left column order. The result includes lineage with the source IDs, versions, operation, pairs and result name. The tagged JSON Lines snapshot supplies the initial bytes for derived data. Use lineage to distinguish derived inputs from JSON uploads. History exports also carry lineage. Recipes carry derived_input for downstream steps. Code generation and exact replay return 422 for derived inputs.

## Batch 5B local endpoints

POST under /api/v1/sql with the workspace cookie, X-Refyn-Import header set to 1 and a JSON body up to 32 KiB. These routes are omitted in hosted mode. Use a fresh request_id (32 lowercase hexadecimal digits) for each schema or run request.

- /schema takes request_id. Returns active, versions (dataset ID to active version ID), tables, history and elapsed_ms. Each table contains id, name, version label, table and columns with name, logical_type, sql_type and warnings. Use the returned SQL table alias. It combines d_, a normalized ASCII name of up to 40 characters (fallback dataset), and at least six dataset ID characters, extending shared prefixes until unique. Version changes keep the alias for the same name and catalog. Reload the schema after a rename or dataset change and update saved query text. The active ID and version map remain authoritative.
- /run takes request_id, the exact active and versions from /schema and sql (1 to 8,192 characters). Returns columns, rows of strings or nulls, truncated, elapsed_ms, history, active, versions and csv (base64 of the protected UTF-8 CSV). The row count is rows.length. Maximum 64 output columns, 16 KiB encoded column labels, 500 rows and a 512 KiB encoded cell and label budget. Truncation returns only complete rows. The result limit does not bound intermediate work.
- /cancel takes the running request_id and returns 204. Cancellation only targets the authenticated owner's matching ticket. No query identifiers are exposed across sessions.

SQL_BUSY returns 429. SQL_INPUT returns 413. SQL_STALE and SQL_CANCELLED return 409. SQL_TIMEOUT returns 408. SQL_REJECTED and SQL_LIMIT return 422. Error messages avoid exposing raw SQL, source cells and internal paths.

## Batch 5C assessments

Under /api/v1/assessments, GET /catalog returns the session's active dataset, retained schemas and stamp. Use ?stamp_only=true to check freshness. Both POST routes require the normal import header and cookie, stamp and left object with dataset and version IDs. Indices start at zero.

- /readiness requires the active version, task (classification or regression), target index and 1 to 24 feature indices. Optional identifier, temporal and group indices may be null.
- /compare takes a right source from a different dataset, up to 100 one-to-one pairs of left and right column indices and up to eight keys indexing those pairs. Missing, duplicate or incompatible keys reject alignment.

Responses contain configuration and report. Reload the catalog on 409. Combined full snapshots are limited to 500,000 cells and 16 MiB or lower configured limits. Catalog and report responses are capped at 2 MiB. Oversized assessments return 413.
