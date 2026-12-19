# Qyphra Benchmarks (Phase 10C)

Reproducible detection-accuracy and performance benchmarks for Qyphra. All generated archives live inside temporary directories and are deleted on exit; no large binary archives are committed.

## Files

- `detection/corpus/`: versioned synthetic corpus covering Python, JavaScript, TypeScript, Java, Go, TLS settings, and two public-only X.509 certificates (`rsa_1024_sha256.pem`, `ec_p256_sha256.der`, no private keys).
- `detection/labels.json`: independent ground-truth labels (`benchmark_version: "1.0.0"`), authored from source intent prior to running Qyphra.
- `run_detection.py`: evaluates `ecdat.scanner.scan_path(..., include_certificate_key_sizes=True)` and writes `results/detection-results.json`.
- `run_performance.py`: benchmarks deterministic synthetic repositories (`100`, `1,000`, `5,000` source files, dir and ZIP) plus a `48.02 MiB` near-limit archive and a `52 MiB` limit-rejection check, writing `results/performance-results.json`.

## Reproducible commands

```bash
uv run python benchmarks/run_detection.py
uv run python benchmarks/run_performance.py
```

## Detection methodology and matching criteria

- **Match key:** exact multiset match on `(file, line, algorithm)` using Qyphra's canonical algorithm names from `src/ecdat/rules.py`.
- **TLS:** lines setting both minimum and maximum versions carry two expected positives sharing `(file, line, "TLS")`.
- **X.509:** each certificate file carries one expected positive `(file, 1, "X.509")`.
- **Separation:** `expected_negatives` (comments, strings, variable names, unrelated local objects), `dynamic_ambiguous` (runtime variable algorithm args), and `out_of_scope_unsupported` (`blake2b`, `ed25519`) are tracked separately. Lookalikes detected as crypto count as **FP**.

## Detection results (`1.0.0`)

Measured on Python `3.13.14` (`macOS-27.0-arm64-arm-64bit-Mach-O`): `70` expected positives, `16` expected negatives, `4` dynamic ambiguous calls, `5` out-of-scope unsupported patterns, `0` scan errors.

| Category | TP | FP | FN | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Overall** | **63** | **1** | **7** | **0.9844** | **0.9000** | **0.9403** |
| Python | 16 | 0 | 2 | 1.0000 | 0.8889 | 0.9412 |
| JavaScript | 8 | 1 | 1 | 0.8889 | 0.8889 | 0.8889 |
| TypeScript | 5 | 0 | 1 | 1.0000 | 0.8333 | 0.9091 |
| Java | 11 | 0 | 1 | 1.0000 | 0.9167 | 0.9565 |
| Go | 9 | 0 | 2 | 1.0000 | 0.8182 | 0.9000 |
| TLS | 12 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| X.509 | 2 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |

### Transparent detection failures and boundaries

- **False positive (1):** `javascript_cases.js:23` (`helper.createHash("md5")`) matched a local object method because JavaScript receiver resolution does not prove object origin in that pattern.
- **False negatives (7):**
  - `python_cases.py:20` (`hashlib.new("sha-1", data)`): hyphenated alias missed.
  - `python_cases.py:25` (`Cipher(algorithms.TripleDES(key), modes.CBC(iv))`): `TripleDES` missed.
  - `javascript_cases.js:12` (`crypto.createCipheriv("des-ecb", ...)`): `des-ecb` missed.
  - `typescript_cases.ts:15` (WebCrypto `subtle.generateKey({ name: "RSASSA-PKCS1-v1_5", ... })`): missed.
  - `JavaCases.java:23` (`SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")`): missed.
  - `go_cases.go:29` (`ecdh.P256()`): missed.
  - `go_cases.go:30` (`dsa.GenerateParameters(...)`): missed.
- **Ambiguous / unsupported:** `0` ambiguous dynamic calls guessed; `0` unsupported patterns (`blake2b`, `ed25519`) reported.
- Scanner behavior was **not** modified to improve these scores.

## Performance results (`1.0.0`)

**Hardware & software:** Apple M4 (10 cores, `16 GiB` RAM), `macOS-27.0-arm64-arm-64bit-Mach-O`, Python `3.13.14`.

**Methodology:**
- Unified `qyphra scan <target> --all -q` vs. 4 standalone commands (`scan`, `assess`, `graph`, `cbom`) sequentially.
- `1` warm-up run followed by `5` measured runs (`100` and `1,000` files) or `3` measured runs (`5,000` files and `48.02 MiB` archive).
- Peak RSS measured per subprocess via `/usr/bin/time -l` (`maximum resident set size`, bytes converted to MiB). `separate_4` reports the highest RSS across the 4 individual commands.
- `p95` computed via linear interpolation between sorted samples.
- Synthetic repos distribute files evenly across `.py`, `.js`, `.ts`, `.java`, `.go` plus `pyproject.toml` and `package.json`.
- `archive_48mib_near_limit` stores `100` Python files + `12 x 4 MiB` deterministic incompressible pseudo-random blobs (`48.02 MiB` total, staying under CLI `50 MiB` compressed, `5 MiB` per-file, `100 MiB` expanded, and `200:1` ratio limits).

| Workload | Source files | Size | `scan --all` median / p95 | `scan --all` RSS | `scan --all` throughput | 4 standalone median / p95 | 4 standalone max RSS | Speedup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `synth_100_dir` | 100 | 12.6 KiB | 0.3752s / 0.3810s | 149.41 MiB | 266.5 files/s | 0.5046s / 0.5119s | 54.56 MiB | **1.34x** |
| `synth_100_zip` | 100 | 19.8 KiB zip | 0.3898s / 0.3967s | 149.45 MiB | 256.5 files/s | 0.5944s / 0.6410s | 54.67 MiB | **1.52x** |
| `synth_1000_dir` | 1,000 | 125.5 KiB | 0.7664s / 0.7751s | 192.42 MiB | 1,304.9 files/s | 1.0345s / 1.0394s | 97.14 MiB | **1.35x** |
| `synth_1000_zip` | 1,000 | 197.8 KiB zip | 0.8659s / 0.8831s | 192.55 MiB | 1,154.8 files/s | 1.5041s / 1.5134s | 97.39 MiB | **1.74x** |
| `synth_5000_dir` | 5,000 | 629.4 KiB | 2.8133s / 2.8624s | 468.11 MiB | 1,777.3 files/s | 3.6953s / 3.7114s | 277.84 MiB | **1.31x** |
| `synth_5000_zip` | 5,000 | 994.2 KiB zip | 3.4131s / 3.4137s | 468.16 MiB | 1,465.0 files/s | 5.8228s / 5.8288s | 278.94 MiB | **1.71x** |
| `archive_48mib_near_limit` | 100 (+12 blobs) | 48.02 MiB zip | 0.4243s / 0.4253s | 150.31 MiB | 235.7 files/s | 0.6911s / 0.6954s | 53.66 MiB | **1.63x** |

### Key operational notes

- **Archive-limit check:** a `52 MiB` archive was cleanly rejected by default CLI `IngestionLimits` with `RepositoryLimitError: Archive exceeds 52428800 compressed bytes`.
- **Streaming memory stability:** `archive_48mib_near_limit` (`48.02 MiB`) used `150.31 MiB` peak RSS versus `149.45 MiB` for the `19.8 KiB` archive (`+0.86 MiB`).
- **RSS overhead of `scan --all`:** importing `ecdat.retrieval` (which imports `numpy`) adds `~95 MiB` baseline RSS compared to standalone `scan`/`assess`/`graph`/`cbom`, even when no local corpus exists. Worth considering lazy-checking `manifest.json` before importing `numpy` on future worker sizing for `t3.small` (`2 GiB` RAM).
- **Graph limits:** `synth_5000` produced `~10,000` findings, staying under `GraphLimits.max_findings = 12,000`. Real repositories exceeding `12,000` findings or `50,000` nodes/entries fail cleanly with a limit diagnostic.
- **Scope note:** synthetic benchmarks have shallow imports and uniform small files; real monorepos with dense cross-file imports or large single files will exhibit higher graph construction cost and RSS.
