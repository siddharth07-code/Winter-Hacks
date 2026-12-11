# Qyphra local API

Start the API from the project directory.

```bash
uv sync --locked --extra dev
uv run uvicorn ecdat.api:app --host 127.0.0.1 --port 8000 --workers 1 \
  --no-proxy-headers --limit-concurrency 32
```

The server exposes the OpenAPI schema at
`http://127.0.0.1:8000/openapi.json`. The schema and this guide work offline.
Use one Uvicorn process so every request sees the same in-memory jobs.

```bash
curl -fsS http://127.0.0.1:8000/api/v1/health
curl -i -F 'file=@repo.zip;type=application/zip' http://127.0.0.1:8000/api/v1/scans
```

The upload returns HTTP 202 with an `id` and a `Location` header. Poll that
location, then retrieve any result listed in `available_results`. You can also
send the archive as the entire body with `Content-Type: application/zip`.

```bash
SCAN_ID='copy-the-returned-id'
curl -fsS "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID"
curl -fsS "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/cbom" > cbom.json
```

## Endpoints

- `GET /api/v1/health` returns service and API version information.
- `GET /api/v1/upload-limits` returns the active ZIP limits in bytes, counts,
  ratio, and seconds. The upload form uses this endpoint for local validation.
- `POST /api/v1/scans` accepts a raw ZIP or a multipart request with one
  file field named `file`. The server assigns a UUID and ignores the client
  filename.
- `GET /api/v1/scans/{id}` returns `queued`, `running`, `completed`,
  `partial`, or `failed`, along with timestamps, available reports, and
  diagnostics.
- `GET /api/v1/scans/{id}/findings` returns the scan report with
  repository-relative findings.
- `GET /api/v1/scans/{id}/assessment` returns risk and migration assessments.
- `GET /api/v1/scans/{id}/graph` returns the dependency graph, complete
  structural `migration_order`, and assessment-based `migration_plan`.
- `GET /api/v1/scans/{id}/cbom` returns a CycloneDX 1.6 CBOM.

Reports retain their schemas, finding IDs, and CBOM occurrence references.
The API uses `.` as the scan root and replaces raw source excerpts with a
redaction notice in findings, assessment evidence, and CBOM evidence.
The API omits dependency constraints that look like URLs or other
non-version data. Paths in reports identify files inside the uploaded
repository. The graph endpoint exports JSON with structural dependencies
and unknown runtime impact. The additive migration plan references original
graph relationships and includes source locations without source excerpts.
`certificate_work_items` groups certificate assessments by fingerprint and
role, and `candidate_work_item_count` counts each actionable certificate once.
The assessment lists still retain each original occurrence.

Certificate assessments distinguish issuer signatures from subject public keys.
Subject evidence includes available Basic Constraints and Key Usage. Signature
evidence includes the digest and independently decoded RSA-PSS parameters.
Issuer key parameters and deployed use remain unknown.

API errors use `{"error":{"code":"…","message":"…"}}`. An unknown or evicted
job returns 404. An unavailable result returns 409. A full queue returns 429
with `Retry-After`, an oversized upload returns 413, and an upload that takes
too long returns 408. Full staging storage returns 507. Archive validation
runs after acceptance, so an unsafe or malformed ZIP reports `failed` with a
sanitized diagnostic. Expansion and file limits report `archive_limit`.
A `partial` job retains the reports it could generate and lists missing
reports in its diagnostics.

## Processing and limits

An upload reserves a slot before the API reads its body. Raw ZIPs and the
single multipart `file` part stream into one server-named file in a private
temporary directory. The API caps the multipart body at the file limit plus
64 KiB. A bounded worker pool validates and extracts each ZIP, builds a
bounded input snapshot, and calls the Python engines in worker threads.
Workers serialize reports before publishing them and delete uploads on
completion or failure. Extraction directories are scoped to each job.

These environment settings are read at startup:

- `QYPHRA_API_MAX_UPLOAD_BYTES` defaults to 100 MiB (104,857,600 bytes).
- `QYPHRA_API_MAX_EXPANDED_BYTES` defaults to 512 MiB of extracted data.
- `QYPHRA_API_MAX_FILE_BYTES` defaults to 16 MiB per extracted file.
- `QYPHRA_API_MAX_FILES` defaults to 20,000 extracted files.
- `QYPHRA_API_MAX_ARCHIVE_MEMBERS` defaults to 50,000 ZIP entries, including
  ignored entries. It also bounds the number of extracted paths.
- `QYPHRA_API_MAX_COMPRESSION_RATIO` defaults to 200:1 for entries above
  256 KiB expanded. ZIP directory metadata is capped at 16 MiB.
- `QYPHRA_API_UPLOAD_TIMEOUT_SECONDS` defaults to 120 seconds.
- `QYPHRA_API_WORKERS` defaults to 2.
- `QYPHRA_API_QUEUED_JOBS` defaults to 4. Active uploads, queued jobs, and
  running jobs share the combined admission limit.
- `QYPHRA_API_RETAINED_JOBS` defaults to 8 terminal jobs. The store evicts the
  oldest completed record when it reaches the limit.
- `QYPHRA_API_MAX_RESULT_BYTES` defaults to 12 MiB of serialized reports per job.
- `QYPHRA_API_CORS_ORIGINS` accepts comma-separated loopback HTTP(S) origins.
  Defaults allow `localhost` and `127.0.0.1` on ports 3000, 5173, and 6001.
  When an override includes `localhost:6001` or `127.0.0.1:6001`, both are
  allowed for that scheme. Other origins require an exact match. An empty
  setting disables cross-origin access.

The API accepts stored and deflated ZIP entries. It validates paths,
member types, local headers, and compression ratios even under ignored
directories such as `.git`, `node_modules`, `.venv`, and `.next`.
Ignored entries are never decompressed, so they do not use expanded-byte or
extracted-file budgets. Graph construction and report storage have separate
limits. Host validation accepts loopback names and addresses, and the API
rejects requests from browser origins outside the allowlist.

At default concurrency, plan for up to 600 MiB of staged uploads plus
1 GiB of extracted file content, along with filesystem overhead. Raising
the limits can increase temporary disk use, worker memory, and scan time.

`create_app(..., store=...)` accepts an async `JobStore` with `get` and
`save` methods. The supplied implementation should publish status and
results together and enforce its retention policy. The default implementation
stores reports in memory and loses them on restart.

## Deployment boundary

Use this API on a trusted local machine and keep the server on loopback.
Production authentication, tenant isolation, durable storage, and distributed
workers are deferred. The upload timeout covers receiving the archive.
Archive and graph limits bound processing input, while running workers have
no hard wall-clock deadline. Graceful shutdown drains accepted jobs.
