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
| POST | /datasets/samples/{sample_id} | stage a synthetic sample through the CSV pipeline |
| GET | /datasets/samples/{sample_id}/download | download the synthetic CSV used for staging |
| GET/DELETE | /datasets/{id} | metadata or delete with authorization |
| GET | /datasets/{id}/rows | version, page/page_size, supported filters/sort; rows with stable IDs and total |
| GET | /datasets/{id}/profile | version-specific profile |
| GET | /datasets/{id}/quality | score, dimensions, findings, evidence and methodology |
| GET | /datasets/{id}/recommendations | compatible suggestions |
| PATCH | /datasets/{id}/quality/reviews | version-scoped issue review/accept status, not a data mutation |
| POST | /transformations/preview | dataset_id, version_id, operation, parameters; preview_id, impact, warnings, changed rows |
| POST | /transformations/apply | dataset_id, preview_id, expected_version_id, explicit branch-discard confirmation if needed; return new version |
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

1. Send `POST /sessions` to obtain a random HttpOnly, SameSite=Strict cookie (Secure under HTTPS). The response is `{"dataset":null}` or the active Dataset. `GET /sessions/current` returns the same shape without creating a session.
2. Send `POST /datasets/import/preview` with multipart `file` and optional `options` JSON string, or use `POST /datasets/samples/{sample_id}`. The Preview response includes `staged_import_id`, `revision`, `expires_at`, `filename`, `format`, `sheets`, applied `options`, `dataset` (summary or null), `rows` and `replacing`. Rows are arrays in column order. A workbook without a selected sheet returns the sheet list and no parsed rows.
3. Send full ImportOptions JSON to `PATCH /datasets/import/preview/{staged_id}`. Fields are nullable `delimiter` (comma, semicolon, tab or pipe), `encoding` (`utf-8-sig`, `utf-16` or `cp1252`), `header_row` (one-based 1–100, null generates names), and `sheet` (worksheet name). Omitted fields default to null except `header_row` (1). JSON derives headers from keys. A successful reparse issues a new revision. A failed reparse preserves the staged preview.
4. Send `{"staged_import_id":"…","revision":"…","replace":false}` to `POST /datasets/import/confirm`. Replacement requires `replace:true` and the same active dataset observed by the preview. Repeating the last successful confirmation returns the same Dataset while it is active. Dataset contains the summary plus `id`, `initial_version_id` and `expires_at`. The summary contains filename, format, byte size, row and column counts, named columns with logical and Pandas storage types, configuration and warnings.
5. `DELETE /datasets/import/preview/{staged_id}` returns 204 and leaves the active dataset alone. Foreign, expired and unknown staged IDs share a 404 response. Server paths are private.

Mutations require `X-Refyn-Import: 1`. Refyn rejects cross-site browser mutations and does not grant CORS. Errors use `{"error":{"code":"…","message":"…","details":{}}}`. Status codes include 400 invalid multipart, 401 missing or expired import session, 403 missing mutation protection, 404 unavailable preview, 409 stale revision or unapproved replacement, 413 resource limits, 415 unsupported format or content type, 422 invalid data or settings, 429 capacity and 500 temporary storage failure.
