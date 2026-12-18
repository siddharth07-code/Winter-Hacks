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
```

Workspace endpoints require an access token from the configured Cognito app
client. FastAPI reads `COGNITO_REGION`, `COGNITO_USER_POOL_ID`, and
`COGNITO_APP_CLIENT_ID` from the root `.env` or process environment. It validates
the RS256 signature against cached pool keys, verifies the issuer and expiry,
and checks `token_use=access` and `client_id`. Missing configuration or invalid
authentication returns `401`. A different owner's scan ID returns the same
`404 scan_not_found` response as an unknown or expired ID. The API never takes
ownership from an upload field, query parameter, or custom identity header.

For an authenticated API smoke test, supply a short-lived access token in
`QYPHRA_ACCESS_TOKEN` without putting it in the repository or command history.

```bash
api_curl() {
  printf 'header = "Authorization: Bearer %s"\n' "${QYPHRA_ACCESS_TOKEN:?set a Cognito access token}" |
    curl --config - "$@"
}
api_curl -i -F 'file=@repo.zip;type=application/zip' http://127.0.0.1:8000/api/v1/scans
```

The upload returns HTTP 202 with an `id` and a `Location` header. Poll that
location, then retrieve any result listed in `available_results`. You can also
send the archive as the entire body with `Content-Type: application/zip`.

```bash
SCAN_ID='copy-the-returned-id'
api_curl -fsS "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID"
api_curl -fsS "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/cbom" > cbom.json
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
- `GET /api/v1/scans/{id}/findings/{finding_id}/guidance` returns one cited
  guidance row using the retained public finding and local standards index.
  If the corpus is unavailable, it returns `503 corpus_unavailable`.
- `GET /api/v1/scans/{id}/assessment` returns risk and migration assessments.
- `GET /api/v1/scans/{id}/graph` returns the dependency graph, complete
  structural `migration_order`, and assessment-based `migration_plan`.
- `GET /api/v1/scans/{id}/cbom` returns a CycloneDX 1.6 CBOM.

Reports retain their schemas, finding IDs, and CBOM occurrence references.
The API uses `.` as the scan root. Findings and assessment evidence can show
a generated structure such as `hashing(MD5, [redacted])`. The Findings
metadata identifies these excerpts as `structural-v1`. The structure uses
the scanner's operation vocabulary and canonical algorithm names. Raw
source, argument values and comments never enter this representation.
When an operation cannot be resolved safely, the API shows the redaction
notice. A scanner-recognized Node.js hash method can remain as structured
metadata so the client can distinguish hashing from keyed authentication.
The findings export still withholds inferred source parameters and
certificate subject key sizes. CBOM occurrence references are unchanged.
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
- `QYPHRA_API_CORPUS_DIRECTORY` defaults to `.qyphra-corpus` relative to the
  API working directory. Use `qyphra corpus --directory PATH index` to build
  the index for an already cached corpus at a custom path.
- `QYPHRA_API_CORS_ORIGINS` accepts comma-separated loopback HTTP(S) origins
  or explicit HTTPS production origins (no wildcards, paths, trailing
  slashes, or non-loopback `http://` origins). Defaults allow `localhost` and
  `127.0.0.1` on ports 3000, 5173, and 6001. When an override includes
  loopback `localhost:6001` or `127.0.0.1:6001`, both are allowed for that
  scheme. Other origins require an exact match. An empty setting disables
  cross-origin access.
- `QYPHRA_API_ALLOWED_HOSTS` accepts comma-separated explicit `Host` entries
  (loopback hosts, explicit DNS hostnames, or explicit public unicast IPv4
  addresses, with an optional `:port`; no wildcards, CIDRs, or private/link-local
  IPs). Defaults allow `localhost`, `127.0.0.1`, and `[::1]`.

The API accepts stored and deflated ZIP entries. It validates paths,
member types, local headers, and compression ratios even under ignored
directories such as `.git`, `node_modules`, `.venv`, and `.next`.
Ignored entries are never decompressed, so they do not use expanded-byte or
extracted-file budgets. Graph construction and report storage have separate
limits. Host validation checks each request against `QYPHRA_API_ALLOWED_HOSTS`
(rejecting duplicate, malformed, or unlisted `Host` headers), and the API
rejects requests from browser origins outside the `QYPHRA_API_CORS_ORIGINS`
allowlist.

At default concurrency, plan for up to 600 MiB of staged uploads plus
1 GiB of extracted file content, along with filesystem overhead. Raising
the limits can increase temporary disk use, worker memory, and scan time.

`create_app(..., store=...)` accepts an async `JobStore` with `get` and
`save` methods. The supplied implementation should publish status and
results together and enforce its retention policy. The default implementation
stores reports in memory and loses them on restart.

### Scan lifecycle and storage audit

The default store retains the eight most recently finished jobs, with a
12 MiB aggregate serialized report budget per job. That caps retained
report bytes at 96 MiB per process. Running workers also hold decoded
scan inputs, graph objects, and intermediate serialization buffers, so
this budget is a limit on stored reports. The two workers and four queued
slots also cover uploads in progress. Each worker removes its staged ZIP
after processing, extraction uses a temporary directory, and a graceful
shutdown drains jobs and removes the staging directory. Forced process
termination can leave temporary files behind.

A local one-worker Uvicorn process using the default application settings
accepted ten scans of a 48-file synthetic repository in two concurrent
batches. Eight jobs remained accessible with 5,459,520 bytes of reports
in total. Process RSS went from 75,088 KiB at readiness to 86,192 KiB
after retention filled. This is a small-fixture measurement. Worker peak
memory depends on archive contents and graph size. No staged ZIPs remained
after processing and no temporary entries remained after graceful stop.
Restarting Uvicorn returned `404 scan_not_found` for a retained scan.

## Deployment boundary

Use this API on a trusted local machine and keep the server on loopback.
Ownership is per verified Cognito subject. Shared deployment still needs
durable storage, tenant policy, and distributed workers. JWT verification is
local after loading Cognito's JWKS, so a previously issued access token can
remain valid until expiry after logout. The upload timeout covers receiving the archive.
Archive and graph limits bound processing input, while running workers have
no hard wall-clock deadline. Graceful shutdown drains accepted jobs.

### Phase 9 persistence requirements

- Persist job status, ownership, diagnostics, artifact metadata, and result
  references across process restarts. Make status and artifact availability
  visible together. Enforce tenant ownership on every job and artifact read.
- Keep archives and reports in durable storage with independent size and
  retention policies. Make expiry and cleanup safe to retry, including after
  worker termination. Set limits on retained bytes as well as job counts.
- Use a durable queue and worker leases or heartbeats. Define timeouts,
  retry limits, idempotent job completion, and recovery for interrupted
  scans or partial result writes.
- Measure peak memory and disk use with representative large repositories
  before choosing worker sizing. Set concurrency, disk, and execution
  limits per worker. Keep temporary storage separate from durable job state.

The current API enforces loopback access and per-user scan ownership.
External deployment still requires tenant policy, durable jobs and artifacts,
and operational limits for shared infrastructure. A shared `JobStore` by itself
would leave uploads and the worker queue process-local.

### S3 scan artifacts

Enable durable artifacts by adding these settings to the existing root `.env`.
The API also accepts the same settings from the process environment.

```dotenv
QYPHRA_API_S3_ENABLED=true
S3_BUCKET_NAME=qyphra-scan-artifacts-657372248042
AWS_REGION=us-east-1
QYPHRA_API_S3_CONNECT_TIMEOUT=3
QYPHRA_API_S3_READ_TIMEOUT=15
QYPHRA_API_S3_ATTEMPTS=3
```

Timeouts are in seconds per SDK connection or read. Attempts include the
initial request. Botocore uses standard retries for retryable request failures.
If a response body transfer fails after headers arrive, the API returns a
retryable 503 and the caller can repeat the GET. Use the standard AWS credential
chain, such as a local AWS profile selected in the process environment or a
deployed IAM role. The API does not read static credentials from the project
configuration. S3 is opt-in and the local memory store remains the default.

Each terminal scan is published with one SSE-S3 PUT at
`users/{sha256(verified Cognito sub)}/scans/{scan UUID}/reports.bin`.
A bounded header holds status and report byte lengths. Status requests read
only the header, and authorized report requests read the header and the
requested report range. The report remains subject to the existing output
size limits. Only the API's existing public report payloads are persisted.
Source ZIPs, extracted files and raw scanner output stay out of S3. Reports
can still contain repository paths, dependency names and analysis metadata.
The API serves reports with the existing JSON contracts and never issues
S3 URLs.

Send an authenticated `DELETE /api/v1/scans/{id}` to remove a terminal scan.
The API returns 204 on success, 409 for an active scan and 404 for an absent
or inaccessible scan. A failed delete leaves the existing key available for
retry. S3 can return 403 for a missing key, so the backend checks only the
exact key prefix to distinguish absence from a permission failure.

Use the following identity policy for the backend role. The role serves all
tenants and the application enforces the subject boundary. The scoped listing
permission supports only the missing-key check.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042/users/*/scans/*/reports.bin"
    },
    {
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042",
      "Condition": {
        "StringLike": {"s3:prefix": "users/*/scans/*/reports.bin"}
      }
    }
  ]
}
```

In a versioned bucket, DELETE adds a delete marker and old versions can still
incur charges. Configure Lifecycle rules for the dedicated scan prefix to
expire current artifacts after the desired retention period, expire noncurrent
versions, and remove expired delete markers. Use a separate approved administrative
process if immediate permanent version deletion is required. The app role has
no version listing or permanent version deletion permissions. See the
[AWS guide to deleting object versions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeletingObjectVersions.html).

Completed status and reports can be retrieved by known scan ID after restart.
Queued and running jobs, staging files, and the worker queue remain local.
Durable scan history, queue recovery and cross-instance admission control
require separate persistence. If a PUT fails, the local job reports a storage
failure. In the case of a lost acknowledgment, S3 may have accepted the
object and it can be recovered by its existing scan ID after restart. Lifecycle
rules also cover such objects and versions left by SDK retries.

### DynamoDB scan history

Qyphra can persist scan metadata in the existing `qyphra-scans` table.
The partition key is `user_id` (String), taken from the verified Cognito
subject. The sort key is `scan_id` (String). Each record stores the lifecycle
state and timestamps, result types, diagnostics, scanner version, ingestion
limits and the S3 bundle reference when reports exist. It does not store ZIPs,
raw findings, or report bodies. Keep S3 enabled in DynamoDB mode so reports
remain available after restart.

Keep these settings in the root `.env` while preparing the runtime identity.

```dotenv
QYPHRA_API_DYNAMODB_ENABLED=false
DYNAMODB_TABLE_NAME=qyphra-scans
AWS_REGION=us-east-1
QYPHRA_API_DYNAMODB_RETENTION_DAYS=0
QYPHRA_API_DYNAMODB_CONNECT_TIMEOUT=3
QYPHRA_API_DYNAMODB_READ_TIMEOUT=10
QYPHRA_API_DYNAMODB_ATTEMPTS=3
```

The API also accepts `QYPHRA_API_DYNAMODB_TABLE` and
`QYPHRA_API_DYNAMODB_REGION` as overrides. Timeouts are in seconds per SDK
connection or read. Attempts include the initial request. To enable the
feature, use a dedicated non-root AWS runtime identity with temporary
credentials and existing S3 access. Grant it `dynamodb:GetItem`,
`dynamodb:PutItem`, `dynamodb:Query`, `dynamodb:UpdateItem`, and
`dynamodb:DeleteItem` on
`arn:aws:dynamodb:us-east-1:657372248042:table/qyphra-scans`. Then set
`QYPHRA_API_DYNAMODB_ENABLED=true` and `QYPHRA_API_S3_ENABLED=true`.
The shared runtime role can access the table, and the API enforces tenant
isolation using the authenticated subject on every key and query. It needs
no DynamoDB table-wide Scan or TTL administration permissions.

Authenticated `GET /api/v1/scans` returns a bounded page of scan statuses and
an optional `next_cursor`. Send the cursor from one response to fetch the
next page. The existing sort key is the scan UUID, so page boundaries follow
UUID order. The workspace sorts the loaded records by creation time. A page
can contain no visible rows and still have a cursor, because DynamoDB applies
the deletion and expiration filters after reading it. When DynamoDB is
disabled, the response reports `persistent: false` and the workspace uses
its existing browser-session history. Existing S3-only scans are not imported
into DynamoDB.

A positive retention setting writes `expires_at` as a Number in Unix epoch
seconds, based on `finished_at` plus the configured number of days. By default
the value is zero and records have no expiration. Queued and running scans
never receive the attribute. Pending deletions remove it so the record can
track S3 cleanup. The API hides expired records even if the DynamoDB TTL
sweeper is disabled. Changing the interval does not backfill existing rows.
No code enables TTL on the table. Before enabling it manually, coordinate S3
Lifecycle with the metadata retention period and the desired noncurrent
version retention. DynamoDB expiration alone does not delete S3 objects.
See the [DynamoDB TTL documentation](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html).

Scan deletion first marks a terminal record as deleting and hides it from
normal reads, then deletes the S3 object, then removes the DynamoDB record.
Retry the same DELETE after a temporary failure. The marker stays in DynamoDB
until cleanup finishes. A repeated S3 delete can leave another versioned delete
marker, covered by the S3 lifecycle policy. Conditional writes reject stale
lifecycle transitions and writes to records being deleted.

The worker queue, ZIP staging and admission limits remain process-local unless
SQS asynchronous processing is enabled. Restarting FastAPI preserves metadata
and committed results in DynamoDB and S3.

### Amazon SQS asynchronous scan processing

Enable durable distributed scan execution using S3, DynamoDB, and Amazon SQS
(`qyphra-scan-jobs` and `qyphra-scan-dlq` in `us-east-1`).

#### Architecture and execution flow

1. The frontend or API client submits a repository ZIP to `POST /api/v1/scans`
   with an optional `Idempotency-Key` header.
2. FastAPI authenticates the caller via the verified Cognito access token (`sub`).
3. FastAPI streams the upload to a temporary local file, computes its SHA-256
   digest, and uploads the private ZIP to S3 under the dedicated staging prefix
   `staging/users/{sha256(verified Cognito sub)}/scans/{scan UUID}/source.zip`
   with SSE-S3 (`AES256`) encryption, then removes the local temporary file and
   releases its upload slot immediately.
4. FastAPI writes a `queued` scan record to DynamoDB (`qyphra-scans`) storing
   the `source_key`, `archive_sha256`, scanner configuration, and lifecycle state.
5. FastAPI publishes a minimal SQS job message (`schema_version`, `scan_id`,
   `user_id`, `archive_sha256`) to `qyphra-scan-jobs` and marks `enqueued_at` in
   DynamoDB. No source code, filenames, credentials, or access tokens are placed
   in SQS.
6. FastAPI returns HTTP `202 Accepted` with the `JobStatus` and `Location`
   header immediately.
7. A dedicated background worker (`ecdat.api_worker`) long-polls `qyphra-scan-jobs`
   with a 20-second wait (`MaxNumberOfMessages=1`, requesting
   `ApproximateReceiveCount`), validates the payload against the persisted
   DynamoDB record, and atomically claims a `running` lease via a DynamoDB
   conditional write (`lease_token` and `lease_expires_at`).
8. A heartbeat thread extends SQS visibility (`ChangeMessageVisibility` to 900s)
   and renews the DynamoDB lease while `process_archive` runs the existing
   scanner, assessment, dependency graph, and CBOM engines.
9. The worker persists reports privately to an immutable, attempt-specific S3 key
   `users/{sha256(verified Cognito sub)}/scans/{scan UUID}/attempts/{lease_token}/reports.bin`
   (`AES256`), atomically publishes that `report_key` with terminal status
   (`completed`, `partial`, or deterministic `failed`) in DynamoDB conditioned on
   the active `lease_token`, performs version-aware cleanup of `source.zip`
   (deleting all versions and delete markers, queuing transient failures for
   background retry), and deletes the SQS message only after durable completion.
10. A periodic background recovery loop inside `ecdat.api_worker` retries
    deferred `source.zip` cleanups and performs bounded DLQ reconciliation on
    `qyphra-scan-dlq` independently of frontend polling.
11. The frontend polls `GET /api/v1/scans/{id}` and fetches reports from the
    existing `/findings`, `/assessment`, `/graph`, `/cbom`, and `/guidance` APIs.

#### Environment configuration

Keep AWS integrations disabled in the root `.env` until runtime IAM permissions
and temporary AWS credentials are configured:

```dotenv
AWS_REGION=us-east-1
S3_BUCKET_NAME=qyphra-scan-artifacts-657372248042
QYPHRA_API_S3_ENABLED=false
DYNAMODB_TABLE_NAME=qyphra-scans
QYPHRA_API_DYNAMODB_ENABLED=false
QYPHRA_API_SQS_ENABLED=false
SQS_SCAN_QUEUE_URL=https://sqs.us-east-1.amazonaws.com/657372248042/qyphra-scan-jobs
SQS_SCAN_DLQ_URL=https://sqs.us-east-1.amazonaws.com/657372248042/qyphra-scan-dlq
QYPHRA_SCAN_WORKER_ENABLED=false
```

Additional tunable settings (all optional with production defaults):

- `QYPHRA_API_SQS_WAIT_SECONDS=20` (SQS long-poll wait time, 0–20 seconds).
- `QYPHRA_API_SQS_VISIBILITY_TIMEOUT=900` (primary visibility and lease window).
- `QYPHRA_API_SQS_MAX_RECEIVES=3` (must match the SQS redrive `maxReceiveCount`).
- `QYPHRA_API_SQS_HEARTBEAT_INTERVAL=60` (visibility and lease renewal interval).
- `QYPHRA_API_SQS_BACKOFF_BASE_SECONDS=15` and
  `QYPHRA_API_SQS_BACKOFF_MAX_SECONDS=900` (exponential retry backoff bounds).
- `QYPHRA_API_SQS_READ_TIMEOUT=25` (SDK read timeout; must exceed 20s long poll).
- `QYPHRA_API_SQS_DLQ_RECONCILE_INTERVAL=60` (periodic background DLQ and cleanup interval in seconds).
- `QYPHRA_API_SQS_DLQ_RECONCILE_MAX_MESSAGES=10` (maximum DLQ messages reconciled per tick).
- `QYPHRA_API_SOURCE_CLEANUP_RETRY_LIMIT=5` (maximum deferred `source.zip` cleanup retries per scan).
- `QYPHRA_API_STALE_SCAN_SECONDS=120` (age before reconciling un-enqueued scans).
- `QYPHRA_API_WORKER_SHUTDOWN_GRACE_SECONDS=30` (graceful `SIGTERM` drain window).

#### Worker startup commands

Start the dedicated background worker in a separate process (with temporary AWS
credentials from an IAM role or SSO session, and the four AWS enable flags set
to `true`):

```bash
uv run --locked python -m ecdat.api_worker
# Or via the CLI entrypoint:
uv run --locked qyphra worker --concurrency 2
```

One-shot and DLQ reconciliation commands:

```bash
uv run --locked qyphra worker --once
uv run --locked qyphra worker --reconcile-dlq
```

#### Required IAM permissions

Use temporary credentials via IAM roles (never root credentials or long-lived
IAM user access keys). Both the API role and Worker role enforce tenant
isolation in application code using verified Cognito subjects and persisted
DynamoDB records.

**API server runtime role** (staging ZIPs, serving reports, cleaning up deleted scan artifacts/versions, reading/creating scan records, enqueuing jobs):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
      "Resource": [
        "arn:aws:s3:::qyphra-scan-artifacts-657372248042/users/*/scans/*/reports.bin",
        "arn:aws:s3:::qyphra-scan-artifacts-657372248042/users/*/scans/*/attempts/*/reports.bin",
        "arn:aws:s3:::qyphra-scan-artifacts-657372248042/staging/users/*/scans/*/source.zip"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "s3:DeleteObjectVersion",
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042/staging/users/*/scans/*/source.zip"
    },
    {
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042",
      "Condition": {
        "StringLike": {
          "s3:prefix": [
            "users/*/scans/*/reports.bin",
            "users/*/scans/*/attempts/*",
            "staging/users/*/scans/*/source.zip"
          ]
        }
      }
    },
    {
      "Effect": "Allow",
      "Action": "s3:ListBucketVersions",
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042",
      "Condition": {
        "StringLike": {
          "s3:prefix": "staging/users/*/scans/*/source.zip"
        }
      }
    },
    {
      "Effect": "Allow",
      "Action": [
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:Query",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem"
      ],
      "Resource": "arn:aws:dynamodb:us-east-1:657372248042:table/qyphra-scans"
    },
    {
      "Effect": "Allow",
      "Action": "sqs:SendMessage",
      "Resource": "arn:aws:sqs:us-east-1:657372248042:qyphra-scan-jobs"
    }
  ]
}
```

**Background worker runtime role** (consuming `qyphra-scan-jobs`, extending
visibility, reading and purging `source.zip` versions, publishing immutable
attempt `reports.bin`, updating DynamoDB, and periodic DLQ reconciliation on
`qyphra-scan-dlq`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": [
        "arn:aws:s3:::qyphra-scan-artifacts-657372248042/users/*/scans/*/reports.bin",
        "arn:aws:s3:::qyphra-scan-artifacts-657372248042/users/*/scans/*/attempts/*/reports.bin",
        "arn:aws:s3:::qyphra-scan-artifacts-657372248042/staging/users/*/scans/*/source.zip"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "s3:DeleteObjectVersion",
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042/staging/users/*/scans/*/source.zip"
    },
    {
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042",
      "Condition": {
        "StringLike": {
          "s3:prefix": [
            "users/*/scans/*/reports.bin",
            "users/*/scans/*/attempts/*/reports.bin",
            "staging/users/*/scans/*/source.zip"
          ]
        }
      }
    },
    {
      "Effect": "Allow",
      "Action": "s3:ListBucketVersions",
      "Resource": "arn:aws:s3:::qyphra-scan-artifacts-657372248042",
      "Condition": {
        "StringLike": {
          "s3:prefix": "staging/users/*/scans/*/source.zip"
        }
      }
    },
    {
      "Effect": "Allow",
      "Action": [
        "dynamodb:GetItem",
        "dynamodb:UpdateItem"
      ],
      "Resource": "arn:aws:dynamodb:us-east-1:657372248042:table/qyphra-scans"
    },
    {
      "Effect": "Allow",
      "Action": [
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:ChangeMessageVisibility",
        "sqs:GetQueueAttributes"
      ],
      "Resource": "arn:aws:sqs:us-east-1:657372248042:qyphra-scan-jobs"
    },
    {
      "Effect": "Allow",
      "Action": [
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:GetQueueAttributes"
      ],
      "Resource": "arn:aws:sqs:us-east-1:657372248042:qyphra-scan-dlq"
    }
  ]
}
```

#### Retry and DLQ behavior

- Standard SQS queues provide at-least-once delivery. Duplicate deliveries for
  an already terminal scan are acknowledged and discarded without overwriting
  DynamoDB or S3. Duplicate deliveries while another worker holds a live
  DynamoDB lease have their visibility deferred past the active lease window so
  they do not trigger spurious DLQ redrive.
- Deterministic archive errors (`invalid_archive`, `archive_limit`,
  `repository_limit`, missing or tampered `source.zip`) transition the scan to
  terminal `failed` immediately and delete the SQS message without retrying.
- Transient failures (S3/DynamoDB outages, unexpected worker exceptions) on
  attempts 1 and 2 release the DynamoDB lease back to `queued` and update SQS
  visibility with bounded exponential backoff (`15s * 2^(receive-1)` with
  jitter, capped at 900s) without deleting the message.
- On receive `>= 3` (`maxReceiveCount=3`), transient failures record terminal
  `failed` (`worker_retries_exhausted`) in DynamoDB and reset visibility to `0`
  without deleting, allowing SQS to route the message to `qyphra-scan-dlq`.
- Malformed or unparseable poison messages are logged without exposing payload
  contents and left unacknowledged with `VisibilityTimeout=0` so SQS routes them
  to `qyphra-scan-dlq` after 3 receives.

#### Failure recovery procedures

- **Worker crash mid-scan**: When SQS visibility expires (or immediately on
  `SIGTERM` if a scan exceeds the shutdown grace window and releases its lease),
  another worker reclaims the expired `running` lease via a conditional write
  and re-runs the scan from S3 `source.zip`.
- **Crash between S3 `reports.bin` write and DynamoDB commit**: Both the worker
  before re-scanning and `GET /api/v1/scans/{id}` reconciliation check S3 for a
  committed `reports.bin` header on stale scans and reconcile DynamoDB to the
  persisted terminal state without re-running the scanner.
- **Crash between DynamoDB `queued` creation and SQS `SendMessage`**: Reads on
  `GET /api/v1/scans/{id}` or `GET /api/v1/scans` detect `queued` records older
  than `QYPHRA_API_STALE_SCAN_SECONDS` with no `enqueued_at` timestamp, verify
  `source.zip` in S3, and re-enqueue to SQS (or mark `staging_incomplete` if
  `source.zip` was never staged).
- **DLQ exhaustion after hard crash (`SIGKILL`) on final attempt**: Run
  `uv run --locked qyphra worker --reconcile-dlq` to inspect `qyphra-scan-dlq`,
  mark any non-terminal scan as `failed` (`dlq_exhausted`), and clear processed
  DLQ entries.

#### Local development and deployment requirements

- **Local development**: Keep `QYPHRA_API_S3_ENABLED=false`,
  `QYPHRA_API_DYNAMODB_ENABLED=false`, `QYPHRA_API_SQS_ENABLED=false`, and
  `QYPHRA_SCAN_WORKER_ENABLED=false`. FastAPI runs in-process workers and
  synchronous test suites (`pytest`, Playwright) with zero AWS dependencies.
- **Deployment requirements**: Run FastAPI statelessly behind an HTTPS
  reverse proxy with `QYPHRA_API_S3_ENABLED=true`,
  `QYPHRA_API_DYNAMODB_ENABLED=true`, `QYPHRA_API_SQS_ENABLED=true`, explicit
  `QYPHRA_API_ALLOWED_HOSTS` (for example the public Elastic IP or API domain),
  and explicit `https://` frontend origins in `QYPHRA_API_CORS_ORIGINS`. Run one
  or more independent `ecdat.api_worker` processes with
  `QYPHRA_SCAN_WORKER_ENABLED=true`. Keep all SQS queues and S3 buckets private
  with SSE enabled.

#### Proposed S3 lifecycle configuration (apply after approval)

S3 lifecycle `Prefix` filters do not support wildcards, so staged ZIPs live
under `staging/` separately from published reports under `users/`:

1. **Rule `expire-staged-source-zips`** (`Prefix: "staging/"`):
   - `Expiration.Days = 1` (fallback expiry for uploads abandoned before
     completion; primary SQS retention is 4 days, so increase to `5` days if
     delayed DLQ recovery should keep raw source past 24 hours).
   - `NoncurrentVersionExpiration.NoncurrentDays = 1` (purges any retained
     versioned `source.zip` objects if immediate `DeleteObjectVersion` failed or
     was denied).
   - `AbortIncompleteMultipartUpload.DaysAfterInitiation = 1`.
   - `ExpiredObjectDeleteMarker = true`.
2. **Rule `expire-scan-reports`** (`Prefix: "users/"`):
   - Coordinate `Expiration.Days` and `NoncurrentVersionExpiration.NoncurrentDays`
     with `QYPHRA_API_DYNAMODB_RETENTION_DAYS` (plus `ExpiredObjectDeleteMarker = true`)
     so orphan attempt artifacts and deleted report versions expire on schedule.
