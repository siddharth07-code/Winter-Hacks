<div align="center">

<h1>Qyphra.</h1>

<p><strong>Discover. Assess. Evolve.</strong></p>

<p>
  Cryptographic inventory, deterministic risk assessment, dependency impact analysis,<br />
  and post-quantum migration planning for multi-language repositories.
</p>

<p>
  <a href="https://qyphra.amplify.app/">
    <img src="https://img.shields.io/badge/Live_App-qyphra.amplify.app-35d9a0?style=flat-square&labelColor=0c1110" alt="Live App" />
  </a>
  <a href="https://www.python.org/downloads/">
    <img src="https://img.shields.io/badge/Python-%E2%89%A53.11-eef4ef?style=flat-square&labelColor=141b19" alt="Python 3.11+" />
  </a>
  <a href="https://nextjs.org/">
    <img src="https://img.shields.io/badge/Next.js-16.5.1-eef4ef?style=flat-square&labelColor=141b19" alt="Next.js 16.5.1" />
  </a>
  <a href="https://cyclonedx.org/specification/overview/">
    <img src="https://img.shields.io/badge/CBOM-CycloneDX_1.6-eef4ef?style=flat-square&labelColor=141b19" alt="CycloneDX 1.6" />
  </a>
  <a href="https://csrc.nist.gov/projects/post-quantum-cryptography">
    <img src="https://img.shields.io/badge/Standards-FIPS_203%20%7C%20204%20%7C%20205-eef4ef?style=flat-square&labelColor=141b19" alt="NIST FIPS 203, 204, and 205" />
  </a>
  <img src="https://img.shields.io/badge/AWS-us--east--1-eef4ef?style=flat-square&labelColor=141b19" alt="AWS us-east-1" />
</p>

<p>
  <a href="https://qyphra.amplify.app/">Launch Workspace</a> ·
  <a href="#aws-architecture">AWS Architecture</a> ·
  <a href="#cli-reference">CLI Reference</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#development">Development</a> ·
  <a href="docs/api.md">API Docs</a>
</p>

</div>

---

Qyphra scans source repositories, X.509 certificates, TLS settings, and package manifests without executing untrusted code. It produces file-and-line cryptographic provenance, deterministic Policy 1.0 risk scores, static dependency graphs, cited NIST and IETF guidance, and CycloneDX 1.6 Cryptographic Bills of Materials (CBOM).

The platform runs as a local CLI (`qyphra`, with `ecdat` compatibility), a FastAPI service backed by an asynchronous Amazon SQS worker, and a Next.js scanning workspace deployed at **[qyphra.amplify.app](https://qyphra.amplify.app/)**. Project reference: `SIH26164`.

---

## Installation

Qyphra v0.1.1 is available on [PyPI](https://pypi.org/project/qyphra/) and requires Python 3.11 or later.

```bash
pip install qyphra
```

For an isolated CLI installation with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install qyphra
```

### Quick start

Run these commands from the repository you want to scan:

```bash
qyphra --version
qyphra scan . --all
```

---

## Discover. Assess. Evolve.

| Stage | What Qyphra produces | Primary engine |
| --- | --- | --- |
| **Discover** | Repository-relative findings with file, line, column, algorithm, primitive, redacted structural excerpts, X.509 certificate metadata, and declared crypto packages. | Python stdlib `ast`, Tree-sitter (JS, TS, Java, Go), `cryptography`, manifest parsers |
| **Assess** | Deterministic `0-100` risk scores, remediation priority tiers, confidence ratings, static import graphs, strongly connected component (SCC) migration order, and citations from a local standards corpus. | Policy 1.0 scorer (`ecdat.assessment`), NetworkX graph (`ecdat.graph`), BM25 + TF-IDF LSA retrieval |
| **Evolve** | CycloneDX 1.6 JSON CBOMs with occurrence references, operation-specific migration options toward ML-KEM, ML-DSA, SLH-DSA, AES-GCM, SHA-256, and TLS 1.3, plus structural impact analysis. | CBOM generator (`ecdat.cbom`), migration planner (`ecdat.migration_plan`) |

---

## The problem: cryptographic visibility before quantum transition

Organizations cannot replace vulnerable cryptography until they know where it sits in code, dependencies, and certificates. Three realities drive the migration window:

- **Harvest now, decrypt later.** Encrypted traffic, backups, and long-lived envelopes captured today can be stored and decrypted later if their key establishment lacks post-quantum resistance. IETF RFC 9325 Section 7.3 documents how session secrecy depends on forward-secrecy and key-establishment choices configured in code.
- **Shor's algorithm and asymmetric exposure.** Peter Shor's 1994 algorithm threatens integer factorization (RSA) and discrete-logarithm groups (DSA, ECDSA, ECDH) on cryptographically relevant quantum computers. Meanwhile, symmetric algorithms and hashes require parameter hygiene (such as AES-GCM, SHA-256, and SHA-3).
- **Fragmented inventories.** Real applications scatter primitives across Python, JavaScript, TypeScript, Java, Go, TLS configuration literals, PEM/DER certificates, and transitive package manifests. Manual audits miss call sites and lack structural blast-radius tracking.

> "Do not ignore this. Do not underestimate it. Yes, we were briefed on something. Yes, it's a big deal. No, we can't give you all the details yet. But it is urgent to move encrypted systems to post-quantum (maybe more appropriately called post-AI) standards."
>
> Matthew Prince (`@eastdakota`), CEO of Cloudflare, December 3, 2026

On August 13, 2024, NIST finalized FIPS 203 (ML-KEM), FIPS 204 (ML-DSA), and FIPS 205 (SLH-DSA), giving engineering teams standardized migration targets once their baseline inventory is verified.

---

## Who Qyphra serves

| Audience | Question answered | Key artifact |
| --- | --- | --- |
| Security teams | Where is the repository exposed to classical or quantum risk? | Ranked Policy 1.0 triage (`immediate` 85+, `high` 60+, `planned` 25+, `monitor` 0-24) with separate classical and quantum weights |
| Developers | Which exact line needs attention? | AST and Tree-sitter call-site provenance (`file:line:column`) with redacted structural evidence and no code execution |
| Auditors | What standard backs each finding and artifact? | CycloneDX 1.6 CBOMs plus local standards citations carrying section or physical PDF page anchors and SHA-256 source digests |
| Architects | Which modules should be migrated first? | NetworkX SCC condensation order and impact queries separating confirmed (`1.0`), inferred (`0.65`), and unresolved (`0.0`) edges |

---

## Detection coverage and analysis capabilities

### Language and artifact coverage

| Source | Parser / method | Scope |
| --- | --- | --- |
| Python | Standard-library `ast` | Crypto calls, hashes, symmetric/asymmetric APIs, KDFs, and explicit TLS version settings |
| JavaScript / TypeScript | Tree-sitter | Crypto module calls, Node.js hash methods, CommonJS/ESM imports, and TLS config literals |
| Java | Tree-sitter | Literal algorithms passed to standard cryptography factories and qualified imports |
| Go | Tree-sitter | Direct calls to standard crypto packages, including aliased imports, plus `go.mod` resolution |
| X.509 certificates | `cryptography` (offline) | PEM and DER files; separates subject public key and issuer signature algorithms with Basic Constraints, Key Usage, and RSA-PSS parameter decoding |
| Dependency manifests | `tomllib`, `json`, line parser | `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, and `package.json` |

### Rule inventory (`src/ecdat/rules.py`)

| Category | Detected identifiers | Classical risk profile | Quantum vulnerable |
| --- | --- | --- | --- |
| Hashes | MD5, SHA-1, SHA-224, SHA-256, SHA-384, SHA-512 | Critical (MD5), High (SHA-1), Low (SHA-2) | No |
| Symmetric | DES, 3DES, AES (`CBC`/`GCM`), ChaCha20 (`Poly1305`) | Critical (DES), High (3DES), Low (AES, ChaCha20 baseline) | No |
| Asymmetric / Signatures / Key agreement | RSA, DSA, ECDSA, ECDH, generic Elliptic Curve | High baseline (further adjusted by key size) | Yes |
| Key derivation | PBKDF2, scrypt | Medium (PBKDF2), Low (scrypt) | No |
| Protocol & PKI | Explicit TLS versions, X.509 certificates | Configuration-dependent | Evaluated per role and key |

### Recognized cryptographic dependencies (`src/ecdat/dependencies.py`)

- **PyPI (`pyproject.toml`, `requirements*.txt`):** `argon2-cffi`, `bcrypt`, `cryptography`, `passlib`, `pycryptodome`, `pycryptodomex`, `pyjwt`, `pynacl`, `pyopenssl`.
- **npm (`package.json`):** `@noble/ciphers`, `@noble/curves`, `@noble/hashes`, `argon2`, `bcrypt`, `bcryptjs`, `crypto-js`, `jose`, `jsonwebtoken`, `libsodium-wrappers`, `node-forge`, `tweetnacl`.

### Deterministic risk scoring (Policy 1.0)

Every finding is scored deterministically from `0` to `100` (see [docs/assessment.md](docs/assessment.md)):

1. **Classical base:** larger of algorithm rating and configuration rating (`critical` = 85, `high` = 65, `medium` = 40, `low` = 10, `informational`/`unknown` = 0). Checks include RSA key size floors (`<1024` critical, `1024-2047` high, `2048+` floor), curve strength against a 112-bit classical floor, AES modes (`ECB` high, `CBC`/`CTR`/`CFB`/`OFB` medium, `GCM`/`CCM` low), and explicit TLS settings (`1.0`/`1.1` high, `1.2` ceiling medium, other `1.2`/`1.3` settings low).
2. **Quantum exposure:** `+25` for public-key algorithms vulnerable to sufficiently capable quantum computers (RSA, DSA, ECDSA, ECDH, generic EC).
3. **Operation context:** if the classical base is `>= 40` or quantum exposure adds points, `+10` for observed encryption, signing, or key agreement; `+5` for source key generation.
4. **Priority tiers:** capped at `100`. Immediate (`85-100`), High (`60-84`), Planned (`25-59`), Monitor (`0-24`). Confidence (`low`, `medium`, `high`) is reported separately and flags items needing human review.

Certificates produce two assessments under one finding ID: one for the subject public key and one for the issuer signature.

### Static dependency graph and blast radius

`ecdat.graph` builds directed edges (`imports`, `defined_in`, `contains_operation`, `contains_certificate`, `assessed_by`) across Python, JavaScript/TypeScript, Java, and Go, then contracts cycles into strongly connected components using NetworkX so shared modules appear before importers in `migration_order`.

- **Confirmed (`1.0`):** direct unique match under repository resolution rules.
- **Inferred (`0.65`):** path convention, recognized external library, or uncertain import binding.
- **Unresolved (`0.0`):** preserved import site without guessing a destination.
- **Exports:** JSON (default, including `--impact` breakdowns and additive `migration_plan`) and GraphML (`--graphml`). Runtime impact remains explicitly marked unknown from static analysis alone.

See [docs/graph.md](docs/graph.md).

### Standards-backed guidance and local retrieval corpus

Qyphra ships an offline publication registry (`REGISTRY_VERSION = 2026-12-14` in `src/ecdat/corpus_registry.py`) containing **13** verified publications (12 final, 1 superseded and retained for archival queries):

- **NIST (6):** FIPS 203, FIPS 204, FIPS 205, FIPS 186-5, SP 800-57 Pt. 1 Rev. 5, SP 800-131A Rev. 2 (draft successors Rev. 6 and Rev. 3 are linked in metadata and excluded from ingestion).
- **IETF (7):** RFC 4055, RFC 4772, RFC 5280, RFC 6151, RFC 8446 (superseded by RFC 9846), RFC 9325 (BCP 195), RFC 9846.

Indexing (`qyphra corpus index`) verifies SHA-256 checksums locally and builds `retrieval-v1.npz` using BM25 (`k1=1.2`, `b=0.75`) and corpus-trained TF-IDF latent semantic analysis (max 3,072 terms, up to 128 dimensions) combined with Reciprocal Rank Fusion (`1 / (60 + rank)`). No external embedding API or model download is required.

From the December 14, 2026 evaluation recorded in [docs/retrieval.md](docs/retrieval.md) (18 curated queries across 11 cached publications, 2,335 indexed chunks):

| Method | Recall@5 | MRR@5 |
| --- | ---: | ---: |
| BM25 | 0.8611 | 0.8519 |
| Semantic (TF-IDF LSA) | 0.7778 | 0.5759 |
| Hybrid (RRF) | 0.8611 | 0.7546 |

These scores reflect a small curated query set; verify exact text and publication status against the cited standard before acting on guidance.

### CycloneDX 1.6 CBOM generation

`qyphra cbom` generates CycloneDX 1.6 JSON containing `cryptographic-asset` components, occurrence references (`occurrence/<finding_id>`), dependency relationships, and `ecdat:` properties for downstream audit and tooling compatibility.

---

## Post-quantum migration standards

| Standard | Algorithm | Role | Published | Primary migration path |
| --- | --- | --- | --- | --- |
| [FIPS 203](https://csrc.nist.gov/pubs/fips/203/final) | ML-KEM | Module-lattice key-encapsulation mechanism | Aug 13, 2024 (final) | Key establishment replacing ECDH and RSA key transport (pair with a KDF, AEAD, and reviewed hybrid combiner where needed) |
| [FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) | ML-DSA | Module-lattice digital signature standard | Aug 13, 2024 (final) | Digital signatures replacing RSA, ECDSA, and DSA (validate verification support before flipping signing) |
| [FIPS 205](https://csrc.nist.gov/pubs/fips/205/final) | SLH-DSA | Stateless hash-based digital signature standard | Aug 13, 2024 (final) | Hash-based signature diversity path anchored on SHA-2 or SHAKE |

Supporting guidance references: [NIST SP 800-227](https://csrc.nist.gov/pubs/sp/800/227/final) (KEM recommendations), [NIST SP 800-57 Pt. 1 Rev. 5](https://csrc.nist.gov/pubs/sp/800/57/pt1/r5/final) (key strengths), [NIST SP 800-52 Rev. 2](https://csrc.nist.gov/pubs/sp/800/52/r2/final) (TLS), [NIST SP 800-38D](https://csrc.nist.gov/pubs/sp/800/38/d/final) (AES-GCM), [FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) (SHA-2), and [FIPS 202](https://csrc.nist.gov/pubs/fips/202/final) (SHA-3).

---

## AWS architecture

Qyphra deploys its web frontend on AWS Amplify Hosting and runs its FastAPI API and asynchronous SQS worker on Amazon EC2 (`us-east-1`, Amazon Linux 2023, `t3.small`) using the `QyphraScanArtifactsBackend` IAM instance profile. Services from the launch narration that are **not** yet active are separated explicitly below as **Planned**.

```mermaid
flowchart TB
  User["Browser / API Client"]
  Amplify["AWS Amplify Hosting (Next.js 16)"]
  Cognito["Amazon Cognito (User Pool JWT)"]
  EIP["Elastic IP + Nginx TLS 1.2/1.3"]

  subgraph EC2["Amazon EC2 (t3.small, Amazon Linux 2023)"]
    API["qyphra-api.service (FastAPI / Uvicorn loopback:8000)"]
    Worker["qyphra-worker.service (ecdat.api_worker)"]
  end

  IAM["AWS IAM (QyphraScanArtifactsBackend Role)"]
  S3["Amazon S3 (qyphra-scan-artifacts-657372248042)"]
  DDB["Amazon DynamoDB (qyphra-scans)"]
  SQS["Amazon SQS (qyphra-scan-jobs)"]
  DLQ["Amazon SQS DLQ (qyphra-scan-dlq)"]
  CW["Amazon CloudWatch (Agent: logs & metrics)"]

  subgraph Planned["Planned roadmap (not active in current deployment)"]
    Bedrock["Amazon Bedrock (AI migration synthesis)"]
    KMS["AWS KMS (CMK envelopes)"]
    SM["AWS Secrets Manager (key rotation)"]
    CT["AWS CloudTrail (control-plane audit)"]
  end

  User -->|"HTTPS"| Amplify
  Amplify -->|"/api/auth/* (HttpOnly session)"| Cognito
  User -->|"Bearer JWT + ZIP upload (<=100 MiB)"| EIP
  EIP -->|"Strict Host allowlist"| API
  API -.->|"JWKS RS256 verify"| Cognito
  API -->|"1. Stage source.zip (SSE-S3)"| S3
  API -->|"2. Create queued record"| DDB
  API -->|"3. Send minimal job IDs"| SQS
  SQS -->|"4. 20s long poll & visibility heartbeat"| Worker
  Worker -->|"5. Conditional lease_token"| DDB
  Worker -->|"6. Download source.zip"| S3
  Worker -->|"7. Write attempt reports.bin"| S3
  Worker -->|"8. Commit report_key + cleanup"| DDB
  SQS -.->|"After 3 receives"| DLQ
  DLQ -.->|"Bounded recovery loop"| Worker
  IAM -.->|"Temporary STS creds"| EC2
  EC2 -.->|"Journald, Nginx, CPU/mem/disk"| CW

  Planned -.-> EC2
  style Planned fill:#141b19,stroke:#678079,stroke-dasharray:5 5,color:#adbbb6
  style EC2 fill:#0c1110,stroke:#35d9a0,color:#eef4ef
```

### Service inventory

| AWS service | Status | Role in Qyphra | Boundary / implementation detail |
| --- | --- | --- | --- |
| AWS Amplify Hosting | Operational | Next.js frontend hosting & TLS origin (`qyphra.amplify.app`) | Session cookies stay `HttpOnly`; browser holds only a short-lived memory access token |
| Amazon Cognito | Operational | Regional user authentication (`us-east-1`) | Server-side `/api/auth/*` flow; FastAPI verifies RS256 access tokens (`token_use=access`, `client_id`, `sub`) |
| AWS IAM | Operational | EC2 instance profile (`QyphraScanArtifactsBackend`) | Temporary STS credentials across S3, DynamoDB, SQS, and CloudWatch; no static keys in `.env` |
| Elastic IP | Operational | Stable public IPv4 ingress for Nginx TLS 1.2/1.3 | Strict `QYPHRA_API_ALLOWED_HOSTS` checks; Uvicorn stays bound to loopback port `8000` |
| Amazon EC2 | Operational | Runs `qyphra-api.service` and `qyphra-worker.service` | `t3.small`, Amazon Linux 2023, `systemd` supervision, streaming 100 MiB uploads, graceful `SIGTERM` drain |
| Amazon SQS + DLQ | Operational | Async job queue (`qyphra-scan-jobs`) and `qyphra-scan-dlq` | 20s long polling, 900s visibility + 60s heartbeat, max 3 receives; payload carries only `schema_version`, `scan_id`, `user_id`, `archive_sha256` |
| Amazon S3 | Operational | Private versioned bucket (`qyphra-scan-artifacts-657372248042`) | SSE-S3 (`AES256`) under hashed `sub` prefixes; attempt-specific `reports.bin` keys; version-aware `source.zip` cleanup after completion |
| Amazon DynamoDB | Operational | On-demand scan metadata table (`qyphra-scans`) | Partition key `user_id`, sort key `scan_id`, optional TTL `expires_at`; conditional `lease_token` transitions prevent stale-worker overwrites |
| Amazon CloudWatch | Operational | EC2 host metrics and service logs | CloudWatch Agent ships `/var/log/messages`, Nginx logs, API/worker journald logs, and CPU/memory/disk metrics |
| Amazon Bedrock | Planned | Contextual migration synthesis grounded on verified findings | Not active; current release uses deterministic Policy 1.0 rules and local BM25/LSA retrieval |
| AWS KMS | Planned | Customer-managed key envelopes across S3, SQS, and DynamoDB | Not active; current deployment uses AWS-managed SSE-S3 and SSE-SQS encryption |
| AWS Secrets Manager | Planned | Centralized credential rotation for future integrations | Not active; Cognito client is public (no client secret) and EC2 uses IAM instance profile creds |
| AWS CloudTrail | Planned | Control-plane API audit trail | Not active; complements active CloudWatch operational logs |

### Reliability guarantees in the async pipeline

- **No stale-worker overwrites.** Each worker claims a conditional DynamoDB `lease_token` and writes reports to `users/{sha256(sub)}/scans/{scan_id}/attempts/{lease_token}/reports.bin`. Publishing the winning `report_key` requires the active `lease_token` to match.
- **Minimal SQS payloads.** Queue messages never contain source code, filenames, credentials, or access tokens.
- **Version-aware source cleanup.** Staged `source.zip` objects (including all versions and delete markers) are removed after terminal completion, with deferred retry handling for transient failures.
- **Independent recovery.** A periodic bounded loop inside `ecdat.api_worker` reconciles `qyphra-scan-dlq` messages and retries deferred source cleanups independently of frontend polling.

Full IAM policies, environment variables, and operational tuning are documented in [docs/api.md](docs/api.md).

---

## Technology stack

| Layer | Technologies |
| --- | --- |
| Backend & engines | Python `>=3.11`, FastAPI, Uvicorn, Pydantic v2, `boto3`, `PyJWT`, `cryptography`, NetworkX, NumPy, `pypdf`, `python-dotenv`, `python-multipart` |
| Parsers | Python `ast`, `tree-sitter`, `tree-sitter-go`, `tree-sitter-java`, `tree-sitter-javascript`, `tree-sitter-typescript` |
| Frontend | Next.js `16.5.1`, React `19.2`, TypeScript `5.9`, Tailwind CSS v4, TanStack Query, `@xyflow/react`, Recharts, Three.js, GSAP, Motion, `jose`, `openapi-fetch` |
| Tooling & tests | `uv`, Hatchling, `pytest`, `ruff`, `httpx2`, ESLint, Playwright, `openapi-typescript` |
| Cloud runtime | AWS Amplify Hosting, Amazon Cognito, Amazon EC2, Nginx, `systemd`, Amazon SQS, Amazon S3, Amazon DynamoDB, AWS IAM, Amazon CloudWatch |

---

## Repository structure

```text
.
├── src/ecdat/                  # Scanner package, HTTP API, SQS worker, and CLI
│   ├── cli.py                  # `qyphra` and `ecdat` entry points
│   ├── scanner.py, rules.py    # Multi-language discovery and rule profiles
│   ├── *_discovery.py          # Python AST and Tree-sitter JS/TS/Java/Go extractors
│   ├── certificates.py         # Offline PEM/DER X.509 parser
│   ├── dependencies.py         # Python and Node manifest discovery
│   ├── ingestion.py            # Safe folder and ZIP extraction with limits
│   ├── assessment.py, risk_policy.py, migration*.py
│   ├── graph*.py               # Import resolution, SCC ordering, GraphML export
│   ├── cbom.py                 # CycloneDX 1.6 CBOM generator
│   ├── corpus*.py, retrieval*.py, finding_*.py
│   ├── api.py, api_auth.py, api_engine.py, api_jobs.py, api_models.py
│   └── api_artifacts.py, api_scan_repository.py, api_queue.py, api_worker.py
├── frontend/                   # Next.js 16 scanning workspace and public site
│   ├── src/app/                # `/`, `/about`, `/login`, `/gateway`, `/workspace`, `/api/auth/*`
│   ├── src/components/         # Landing, About narrative/AWS architecture, workspace UI
│   ├── src/lib/                # API client, Cognito helpers, OpenAPI types
│   └── tests/                  # Playwright specs (auth, landing, scan lifecycle, workspace)
├── tests/                      # Python unit and integration tests + crypto fixtures
└── docs/                       # api.md, assessment.md, corpus.md, frontend.md, graph.md, retrieval.md
```

---

## Development

Follow these instructions to run Qyphra from a source checkout.

### Prerequisites

- Python `3.11+` and [`uv`](https://docs.astral.sh/uv/)
- Node.js `20+` and `npm` (for the Next.js workspace)
- Optional: AWS Cognito user pool settings in the root `.env` to authenticate workspace API routes (see [docs/frontend.md](docs/frontend.md))

### 1. Install backend dependencies and run the API

```bash
uv sync --locked --extra dev
uv run uvicorn ecdat.api:app --host 127.0.0.1 --port 8000 --workers 1 \
  --no-proxy-headers --limit-concurrency 32
```

Verify readiness:

```bash
curl -fsS http://127.0.0.1:8000/api/v1/health
```

OpenAPI schema is served offline at `http://127.0.0.1:8000/openapi.json`. By default, AWS integrations (`QYPHRA_API_S3_ENABLED`, `QYPHRA_API_DYNAMODB_ENABLED`, `QYPHRA_API_SQS_ENABLED`, `QYPHRA_SCAN_WORKER_ENABLED`) remain `false` and the API uses its bounded in-memory job store (8 retained terminal jobs, 12 MiB serialized reports per job).

### 2. Optional: run the SQS worker (AWS mode)

When temporary AWS credentials and the four enable flags are configured in the root `.env` (see [docs/api.md](docs/api.md#environment-configuration)):

```bash
uv run --locked python -m ecdat.api_worker
# Or through the CLI:
uv run --locked qyphra worker --concurrency 2
```

### 3. Start the frontend workspace

```bash
cd frontend
npm ci
npm run dev
```

Open `http://localhost:6001/`. Copy `frontend/.env.example` or set `NEXT_PUBLIC_QYPHRA_API_URL` in the root `.env` if the API runs on another host or port.

---

## CLI reference

`qyphra` defaults repository targets to the current directory (`.`) and emits pure JSON on `stdout` so output stays safe to pipe and script. Progress indicators appear only on interactive `stderr` terminals and can be suppressed with `-q` / `--quiet`.

### Quick start

```bash
qyphra scan                               # scan the current directory (JSON)
qyphra scan --all                         # single-pass bundle: findings, assessment, graph, CBOM, optional guidance
qyphra scan --all -f summary              # concise terminal summary
qyphra scan repo --all --out-dir ./reports # write individual artifact files
qyphra assess                             # Policy 1.0 risk triage for .
qyphra graph                              # dependency graph and migration order for .
qyphra cbom -o cbom.json                  # CycloneDX 1.6 CBOM for .
qyphra guide                              # standards-backed guidance for . (repo, ZIP, or report JSON)
qyphra corpus sync                        # download missing allowlisted standards locally
qyphra --version                          # print CLI version
```

Use `uv run qyphra ...` if running from the repository checkout without activating `.venv`.

### Command reference

| Command | Signature | Purpose |
| --- | --- | --- |
| `scan` | `qyphra scan [TARGET=.] [--all] [--out-dir DIR] [--force]` | Scan a directory, file, or ZIP; `--all` runs one extraction and discovery pass to produce all reports |
| `assess` | `qyphra assess [TARGET=.]` | Score findings with Policy 1.0 and emit prioritized migration options |
| `graph` | `qyphra graph [TARGET=.] [-i PATH]... [-g FILE]` | Build the static dependency graph, SCC migration order, and impact breakdown |
| `cbom` | `qyphra cbom [TARGET=.] [-n NAME]` | Generate a CycloneDX 1.6 JSON CBOM |
| `guide` | `qyphra guide [TARGET=.] [-e] [-m METHOD] [-l N] [-d DIR]` | Review cited guidance (or raw citations with `-e`/`--evidence`) for a repo, ZIP, or findings JSON |
| `corpus` | `qyphra corpus <action> [-d DIR]` | Manage the offline standards corpus (`sync`, `index`, `search`, `eval`, `status`, `sources`, legacy actions) |
| `worker` | `qyphra worker [-c N] [--once \| --reconcile-dlq]` | Run the Amazon SQS asynchronous scan worker or bounded DLQ recovery |

### Essential flags

- `-o`, `--output FILE`: write command output to a file path (creates parent directories)
- `-p`, `--pretty`: pretty-print JSON output
- `-f`, `--format {json,summary}`: choose machine-readable JSON (default) or a concise terminal summary (`scan`, `assess`, `graph`, `cbom`, `guide`)
- `-n`, `--name APP`: set application name in CBOM metadata (`cbom`, `scan --all`)
- `-i`, `--impact PATH`: analyze a relative file path or node ID (`graph`, `scan --all`, repeatable)
- `-g`, `--graphml FILE`: write a GraphML export (`graph`, `scan --all`)
- `-d`, `--directory DIR`: select the local standards corpus directory (defaults to `.qyphra-corpus`; accepted before or after `corpus` subcommands)
- `-q`, `--quiet`: suppress `stderr` progress indicators and non-fatal missing-corpus notes
- `-V`, `--version`: print executable name and version

### Behavior and safeguards

- **Single-pass `--all` analysis:** `scan --all` extracts archives once, runs `collect_inputs` (including X.509 certificate key sizes), and discovers manifests once, reusing the same snapshot for findings, assessment, dependency graph, and CBOM.
- **Output-directory safeguards:** `--out-dir` requires `--all` and cannot be combined with `-o`/`--output`. Qyphra rejects output paths inside the scanned directory so generated artifacts are never rescanned, and refuses to overwrite existing files in `--out-dir` unless `--force` is passed.
- **Offline guidance availability:** `scan --all` and `guide` never make network requests. When a usable indexed corpus is missing or stale, `scan --all` keeps `guidance: null`, records the reason in `guidance_status`, omits `guidance.json` from `--out-dir`, prints a non-fatal note on `stderr` (unless `-q`), and returns `0` if the scan itself had no errors. `guide` exits `1` with an actionable message on `stderr`.
- **Graph limits and error handling:** `scan --all` applies `GraphLimits` via `collect_inputs`; repositories exceeding graph bounds fail cleanly with exit `1` rather than writing partial bundles. Input, ingestion, corpus, and usage errors print actionable messages without raw Python tracebacks.
- **Exit codes and JSON parity:** `scan`, `assess`, `graph`, and `guide` exit `1` on recoverable scan errors (while still emitting completed output for `scan`, `assess`, and `graph`). `cbom` preserves its legacy exit code `0`. Existing default JSON schemas remain unchanged.

<details>
<summary>Advanced corpus options</summary>

`qyphra corpus` keeps all legacy actions and defaults alongside the shorter `sync` and `eval` aliases. `-d` / `--directory` may appear either before or after the action, and every action accepts `-o` / `--output FILE` and `-q` / `--quiet`. Corpus commands emit pretty JSON (`indent=2`) by default.

| Action | Usage | Notes |
| --- | --- | --- |
| `sync` | `qyphra corpus sync [SOURCE_ID...] [-r \| --refresh]` | Downloads missing allowlisted publications; `-r`/`--refresh` rechecks cached snapshots |
| `ingest` | `qyphra corpus ingest [SOURCE_ID...]` | Legacy alias for downloading missing sources |
| `refresh` | `qyphra corpus refresh [SOURCE_ID...]` | Legacy alias for rechecking cached sources |
| `index` | `qyphra corpus index [-d DIR]` | Builds `retrieval-v1.npz` from verified local snapshots |
| `search` | `qyphra corpus search <query> [-m {hybrid,bm25,semantic}] [-l N]` | Defaults to `hybrid`, limit `5` |
| `eval` / `evaluate` | `qyphra corpus eval <queries.json>` | Evaluates retrieval against labeled citations |
| `evidence` | `qyphra corpus evidence <report.json> [-m {bm25,semantic,hybrid}] [-l N]` | Preserves legacy default `bm25`, limit `5` (use `guide --evidence` for default `hybrid`) |
| `guidance` | `qyphra corpus guidance <report.json>` | Legacy report-only guidance command |
| `status` / `sources` | `qyphra corpus status` / `qyphra corpus sources` | Inspect local manifest or registered source list |

`ingest`, `refresh`, and `sync` exit nonzero if any source fails.

</details>

<details>
<summary>Advanced worker options</summary>

Requires temporary AWS credentials and the four enable flags in the root `.env` (`QYPHRA_API_S3_ENABLED`, `QYPHRA_API_DYNAMODB_ENABLED`, `QYPHRA_API_SQS_ENABLED`, `QYPHRA_SCAN_WORKER_ENABLED`; see [docs/api.md](docs/api.md#environment-configuration)).

```bash
qyphra worker -c 2             # run continuous SQS worker with concurrency 2
qyphra worker --once           # process a single receive cycle and exit
qyphra worker --reconcile-dlq  # run one bounded DLQ reconciliation pass and exit
```

`--once` and `--reconcile-dlq` are mutually exclusive. `-c` / `--concurrency` must be at least `1` and cannot be combined with `--once` or `--reconcile-dlq` (conflicting or invalid flags exit `2` with usage diagnostics). Missing runtime enable flags also exit `2`.

</details>

### Compatibility with ECDAT

`ecdat` remains available as a compatibility CLI alias (`ecdat = "ecdat.cli:legacy_main"`), accepting the same commands and flags and emitting identical JSON payloads for `scan`, `assess`, `graph`, and `cbom`. The Python distribution is `qyphra`. The import namespace remains `ecdat`, and report schemas retain existing finding IDs, CBOM occurrence references, and `ecdat:` property names.

---

## Testing and verification

Backend (all AWS integration tests use mocked clients):

```bash
uv run pytest
uv run ruff check .
```

Frontend:

```bash
cd frontend
npm run lint
npm run typecheck
npm run build
npm run test:smoke
```

Latest verification on `main`: `212 passed` in `pytest` (all AWS integration tests use mocked clients; live EC2/AWS behavior requires separate environment verification), `ruff check . benchmarks/` passed, `git diff --check` clean, and frontend `lint`, `typecheck`, and `build` passed.

Test suites cover scanner discovery (including multi-language receiver resolution and cipher-mode normalization), ingestion limits, assessment policy, graph resolution, CBOM export, corpus ingestion/retrieval, CLI single-pass/compatibility/error handling, Cognito auth verification, S3 artifact bundles, DynamoDB conditional transitions, SQS worker leases/DLQ reconciliation, and Playwright browser flows (`auth`, `gateway`, `landing`, `observatory`, `orbital-cta`, `scan-history`, `scan-lifecycle`, `workspace`).

---

## Benchmarks

Reproducible detection and CLI performance benchmarks live under [benchmarks/](benchmarks/README.md):

```bash
uv run python benchmarks/run_detection.py --output benchmarks/results/detection-results-10d.json
uv run python benchmarks/run_performance.py --output benchmarks/results/performance-results-10d.json
```

### Detection accuracy (`benchmark_version: 1.0.0`)

Measured on an independent, manually labelled 8-file synthetic corpus (`70` expected positives, `16` benign lookalikes/negatives, `4` dynamic ambiguous calls, `5` out-of-scope unsupported patterns) covering Python, JavaScript, TypeScript, Java, Go, TLS configs, and two public-only X.509 certificates. Match key: exact multiset `(file, line, algorithm)`.

| Run | TP | FP | FN | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline (`detection-results.json`) | 63 | 1 | 7 | 0.9844 | 0.9000 | 0.9403 |
| Post-10D (`detection-results-10d.json`) | 70 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |

`0` ambiguous dynamic calls were guessed and `0` unsupported patterns (`blake2b`, `ed25519`) were reported in either run. Achieving `1.0000` on this known 8-file synthetic corpus does not establish equivalent accuracy on arbitrary real-world repositories; see [benchmarks/README.md](benchmarks/README.md) for methodology, per-category breakdowns, and original failure details.

### CLI performance and memory (`performance-results-10d.json`)

Hardware & software: Apple M4 (10 cores, `16 GiB` RAM), `macOS-27.0-arm64-arm-64bit-Mach-O`, Python `3.13.14`. `1` warm-up + `5` runs (`100`/`1,000` files) or `3` runs (`5,000` files and `48.02 MiB` archive). Peak RSS measured per subprocess via `/usr/bin/time -l`; `p95` uses linear interpolation.

| Workload | Source files | Size | `scan --all` median / p95 | `scan --all` peak RSS | Throughput | 4 standalone median | Max standalone RSS | Speedup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `synth_100_dir` | 100 | 12.6 KiB | 0.3709s / 0.3770s | 149.22 MiB | 269.6 files/s | 0.4999s | 54.62 MiB | 1.35x |
| `synth_100_zip` | 100 | 19.8 KiB zip | 0.3884s / 0.3917s | 149.42 MiB | 257.5 files/s | 0.5649s | 54.62 MiB | 1.45x |
| `synth_1000_dir` | 1,000 | 125.5 KiB | 0.7521s / 0.7550s | 192.23 MiB | 1,329.7 files/s | 1.0321s | 97.20 MiB | 1.37x |
| `synth_1000_zip` | 1,000 | 197.8 KiB zip | 0.8648s / 0.8705s | 192.22 MiB | 1,156.3 files/s | 1.5528s | 97.41 MiB | 1.80x |
| `synth_5000_dir` | 5,000 | 629.4 KiB | 2.8121s / 3.0173s | 466.94 MiB | 1,778.0 files/s | 3.7725s | 278.11 MiB | 1.34x |
| `synth_5000_zip` | 5,000 | 994.2 KiB zip | 3.2802s / 3.2891s | 467.69 MiB | 1,524.3 files/s | 6.0608s | 278.97 MiB | 1.85x |
| `archive_48mib_near_limit` | 100 (+12 blobs) | 48.02 MiB zip | 0.4370s / 0.4462s | 150.02 MiB | 228.8 files/s | 0.7554s | 53.62 MiB | 1.73x |

- A `52 MiB` archive was rejected by default CLI `IngestionLimits` (`Archive exceeds 52428800 compressed bytes`).
- `scan --all` defers importing `numpy` and `ecdat.retrieval` when no local corpus manifest/index exists. On `tests/fixtures`, skipping guidance used `50.28 MiB` peak RSS (`0.13s`), while running with `.qyphra-corpus` present used `144.78 MiB` peak RSS (`0.41s`); those runs execute different corpus paths and are not a direct speedup comparison.
- Synthetic benchmark files are small and shallowly connected; real monorepos with dense imports, large files, or more than `12,000` findings will incur higher RSS/graph cost or hit `GraphLimits`.

---

## Security considerations and limitations

### Security posture

- **Static analysis only.** Repositories are never executed. ZIP ingestion enables strict member checks, central-directory validation, duplicate-path rejection, symlink/encryption rejection, and compression-ratio limits by default in both CLI (`50 MiB` compressed, `100 MiB` expanded, `5 MiB` per file, `10,000` files, `50,000` members, `200:1` ratio above `256 KiB`) and API (`100 MiB` upload cap, `512 MiB` expanded, `16 MiB` per file, `20,000` files, `50,000` members, `200:1` ratio).
- **Tenant isolation.** Ownership is derived solely from verified Cognito `sub` claims. Another user's scan ID returns the same `404 scan_not_found` as an unknown ID.
- **Redacted API output.** Findings expose `structural-v1` excerpts (e.g., `hashing(MD5, [redacted])`) rather than raw source code, comments, or key material. Non-allowlisted `library` identifiers are normalized across Python, Java, Go, and JS/TS.
- **DLQ and cleanup safety.** DLQ reconciliation preserves staged archives while a non-expired `RUNNING` lease is active and leaves unowned orphaned staging to S3 lifecycle policies.
- **Origin and host validation.** FastAPI enforces explicit `QYPHRA_API_ALLOWED_HOSTS` and `QYPHRA_API_CORS_ORIGINS` allowlists (no wildcards, CIDRs, or non-loopback `http://` origins).
- **Private storage and credentials.** EC2 relies on IAM instance profile credentials. S3 objects are private with SSE-S3 encryption; the API never issues S3 URLs.
- **Dependency audits.** `npm audit --omit=dev` in `frontend/` reported `0` vulnerabilities (`info/low/moderate/high/critical: 0`). Isolated `pip-audit` checked all 47 locked Python package-version pairs against the PyPI advisory database and reported `0` known vulnerabilities (Phase 10B).

### Known limitations

- Static scanning cannot observe runtime keys, dynamically selected algorithms, negotiated TLS versions, certificate trust chains, or cross-service call paths; those remain explicitly marked unknown or flagged for human review.
- Locally verified Cognito access tokens can remain valid until expiry after logout.
- Local API mode keeps jobs in memory and loses them on restart unless S3, DynamoDB, and SQS are enabled.
- Immediate permanent deletion of noncurrent S3 object versions depends on coordinated S3 Lifecycle rules (see [docs/api.md](docs/api.md#s3-scan-artifacts)).
- Amazon Bedrock, AWS KMS CMKs, AWS Secrets Manager, and AWS CloudTrail are planned architecture components and are not active in the current deployment.

---

## Documentation

- [docs/api.md](docs/api.md): HTTP endpoints, Cognito auth, limits, S3/DynamoDB/SQS setup, IAM policies, and worker tuning
- [docs/assessment.md](docs/assessment.md): Policy 1.0 scoring rules, configuration checks, and typed Python entry points
- [docs/graph.md](docs/graph.md): Import resolution rules, edge confidence grades, SCC ordering, and GraphML exports
- [docs/corpus.md](docs/corpus.md): Authoritative publication registry, checksums, and ingestion commands
- [docs/retrieval.md](docs/retrieval.md): Chunking, BM25/LSA indexing, RRF ranking, and benchmark results
- [docs/frontend.md](docs/frontend.md): Next.js workspace setup, Cognito session flow, and Playwright tests
- [benchmarks/README.md](benchmarks/README.md): detection-accuracy corpus, performance methodology, and saved benchmark results

---

## Research references

- Peter W. Shor, *Algorithms for Quantum Computation: Discrete Logarithms and Factoring*, FOCS 1994
- [NIST FIPS 203](https://csrc.nist.gov/pubs/fips/203/final): Module-Lattice-Based Key-Encapsulation Mechanism Standard (ML-KEM), August 2024
- [NIST FIPS 204](https://csrc.nist.gov/pubs/fips/204/final): Module-Lattice-Based Digital Signature Standard (ML-DSA), August 2024
- [NIST FIPS 205](https://csrc.nist.gov/pubs/fips/205/final): Stateless Hash-Based Digital Signature Standard (SLH-DSA), August 2024
- [NIST FIPS 186-5](https://csrc.nist.gov/pubs/fips/186-5/final): Digital Signature Standard (DSS), February 2023
- [NIST SP 800-57 Pt. 1 Rev. 5](https://csrc.nist.gov/pubs/sp/800/57/pt1/r5/final) & [SP 800-131A Rev. 2](https://csrc.nist.gov/pubs/sp/800/131/a/r2/final)
- [IETF RFC 9325 (BCP 195)](https://www.rfc-editor.org/info/rfc9325/), [RFC 9846](https://www.rfc-editor.org/info/rfc9846/) (TLS 1.3), [RFC 5280](https://www.rfc-editor.org/info/rfc5280/) (X.509 PKI), [RFC 4055](https://www.rfc-editor.org/info/rfc4055/), [RFC 4772](https://www.rfc-editor.org/info/rfc4772/), [RFC 6151](https://www.rfc-editor.org/info/rfc6151/)
- [CycloneDX 1.6 Specification](https://cyclonedx.org/specification/overview/) (Cryptographic Bill of Materials)
- Matthew Prince (`@eastdakota`), CEO of Cloudflare, December 3, 2026 commentary on post-quantum transition urgency

---

## Contributing and license

Contributions are welcome through GitHub issues and pull requests targeting `main`:

1. Keep changes scoped and preserve existing report schemas, finding IDs, and `ecdat` CLI compatibility.
2. Add or update unit tests using mocked AWS clients (no live AWS credentials in tests or fixtures).
3. Run `uv run pytest`, `uv run ruff check .`, and frontend `lint`, `typecheck`, and `build` before submitting.

Do not commit `.env` files, private keys, tokens, or real repository archives containing secrets.

Qyphra is licensed under the [Apache License 2.0](LICENSE) (`Apache-2.0`).
Third-party dependencies and assets retain their respective licenses and notices.
