# Qyphra

**Discover. Assess. Evolve.**

Agentic cryptographic intelligence and post-quantum migration planning platform.

Project reference SIH26164.

The current release has a local CLI, HTTP API, and scanning workspace. Qyphra scans source repositories, records
cryptographic usage with file-and-line provenance, and generates a CBOM, risk
assessment, and migration dependency graph. AI agents and cloud deployment are
planned for later phases.

## Current capabilities

- Python scanning through the standard-library AST
- JavaScript, TypeScript, Java, and Go scanning through Tree-sitter
- Java discovery for literal algorithms in standard cryptography factories
- Go discovery for direct calls to standard crypto packages, including aliased imports
- Shared, versioned finding schema
- Rules for hashes, symmetric cryptography, RSA, ECDSA, ECDH, and generic EC key generation
- Explicit TLS version settings in source, including minimum and maximum versions
- Offline X.509 discovery for PEM and DER files, with separate subject key and signature algorithms
- Python and Node manifest discovery for crypto-relevant dependencies
- CycloneDX 1.6 CBOM generation with native cryptographic assets and evidence
- Deterministic risk assessment and operation-specific migration guidance
- Static dependency graphs with migration ordering and structural impact analysis
- Secure folder and ZIP repository ingestion with extraction limits and traversal protection
- JSON CLI output and reproducible fixtures/tests

## Run locally

```bash
uv sync --extra dev
uv run qyphra scan tests/fixtures --pretty
uv run qyphra scan path/to/repository.zip --pretty
uv run qyphra cbom tests/fixtures --name demo-application --output cbom.json --pretty
uv run qyphra assess tests/fixtures --output assessment.json --pretty
uv run qyphra graph tests/fixtures --impact python_crypto.py --pretty
uv run pytest
```

See the [assessment policy](docs/assessment.md) for scoring rules, recommendation
examples, and the typed Python entry points.
The [graph guide](docs/graph.md) explains import resolution, impact queries, and exports.
The [local API guide](docs/api.md) covers startup, ZIP uploads, and report retrieval.
The [frontend guide](docs/frontend.md) covers the scanning workspace and browser tests.
The [knowledge corpus guide](docs/corpus.md) explains source verification, local ingestion,
and page-level citations.
The [retrieval guide](docs/retrieval.md) covers local search and benchmark results.

## Compatibility with ECDAT

Qyphra is the new product name, and `qyphra` is the primary command. Existing
`ecdat` commands and their options still work for `scan`, `cbom`, `assess`, and
`graph`. The installed Python distribution and import namespace both remain
`ecdat`. Reports keep their existing schemas, stable IDs, CBOM occurrence
references, and `ecdat:` property names.

## Repository layout

```text
src/ecdat/             scanner package and CLI
frontend/              Next.js scanning workspace
tests/fixtures/        reproducible vulnerable/safe crypto examples
tests/                 unit and integration tests
```

Qyphra performs static discovery without executing the repository. It extracts
ZIP archives into a temporary directory that it cleans up after use. It rejects
traversal paths, symlinks, encrypted members, and archives that exceed file
count or size limits.
