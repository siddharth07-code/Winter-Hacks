# ECDAT

Enterprise Cryptographic Discovery & Analysis Tool (SIH26164).

ECDAT scans source repositories, records cryptographic usage with file-and-line
provenance, and produces machine-readable findings that will feed the CBOM,
dependency graph, quantum-risk engine, migration planner, and sandbox verifier.

## Current milestone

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
- Secure folder and ZIP repository ingestion with extraction limits and traversal protection
- JSON CLI output and reproducible fixtures/tests

## Run locally

```bash
uv sync --extra dev
uv run ecdat scan tests/fixtures --pretty
uv run ecdat scan path/to/repository.zip --pretty
uv run ecdat cbom tests/fixtures --name demo-application --output cbom.json --pretty
uv run pytest
```

## Repository layout

```text
src/ecdat/             scanner package and CLI
tests/fixtures/        reproducible vulnerable/safe crypto examples
tests/                 unit and integration tests
```

ECDAT performs static discovery. It never executes the
repository being scanned. ZIP archives are extracted into an automatically
cleaned temporary directory; traversal paths, symlinks, encrypted members,
oversized members, excessive file counts, and excessive expanded sizes are rejected.
