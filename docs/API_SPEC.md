# API contract baseline
Prefix /api/v1. JSON except multipart import and file downloads. Pydantic schemas and OpenAPI as source of truth, generate TS types. Same-origin session cookie and CSRF on mutations; never authorize based solely on dataset IDs. Every dataset-scoped request checks ownership. Explicit version IDs for reads where needed; active version returned in metadata. JSON missing/nonfinite values represented as null with appropriate reason metadata.

| Method | Route | Contract |
|---|---|---|
| POST | /sessions | create anonymous session, set cookie; return expiration and workspace ID |
| GET | /sessions/current | current session and expiration |
| DELETE | /sessions/current | invalidate and clean session |
| POST | /datasets/import/preview | multipart file + options; staged import ID, sheet/schema/row preview and warnings |
| POST | /datasets/import/confirm | staged import ID + confirmed options; dataset/initial version metadata |
| GET | /datasets/samples | available sample descriptors |
| POST | /datasets/samples/{sample_id} | load sample using same ingestion semantics |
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
