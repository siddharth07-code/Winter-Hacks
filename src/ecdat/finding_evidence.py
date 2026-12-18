"""Opt-in standards lookup for findings from an existing static scan."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from .assessment_context import AssessmentContext, contexts_for
from .assessment_models import Operation
from .corpus_fetch import CorpusError
from .models import CryptoFinding, Primitive
from .retrieval import METHODS, Method, RetrievalIndex
from .retrieval_chunks import Chunk

_CANDIDATE_DEPTH = 50
_MAX_REPORT_BYTES = 16 * 1024 * 1024
_TLS_REQUIREMENTS = {
    "TLS 1.0": "must not negotiate TLS version 1.0",
    "TLS 1.1": "must not negotiate TLS version 1.1",
    "TLS 1.2": "must support TLS 1.2",
    "TLS 1.3": "should support TLS 1.3",
}
_TRANSITIONS = "sp-800-131a-r2"
_SIGNING = {Operation.KEY_GENERATION, Operation.SIGNING, Operation.SIGNATURE}
_MD5_COLLISION = "no longer acceptable where collision resistance is required"
_DES_COMPATIBILITY = "compulsory backward compatibility"


class _ScanInput(BaseModel):
    schema_version: Literal["1.0"]
    findings: list[CryptoFinding] = Field(max_length=12_000)


def load_findings(path: Path) -> list[CryptoFinding]:
    with path.open("rb") as handle:
        content = handle.read(_MAX_REPORT_BYTES + 1)
    if len(content) > _MAX_REPORT_BYTES:
        raise CorpusError("scan report exceeds 16 MiB")
    try:
        return _ScanInput.model_validate_json(content).findings
    except ValidationError:
        raise CorpusError(
            "expected a Qyphra scan or findings JSON report (schema version 1.0)"
        ) from None


@dataclass(frozen=True, slots=True)
class _Lookup:
    topic: str
    query: str
    scope: str
    algorithm: str
    operation: Operation
    key_bits: int | None = None


def _lookup(context: AssessmentContext) -> _Lookup | None:
    algorithm, operation, config = context.algorithm, context.operation, context.configuration
    if algorithm == "TLS" and config.configured_tls_version in _TLS_REQUIREMENTS:
        version = config.configured_tls_version
        return _Lookup(
            "tls_version",
            f"{version} protocol versions {_TLS_REQUIREMENTS[version]}",
            "Protocol version guidance for a static setting. Negotiated version is unknown.",
            version,
            operation,
        )
    if operation == Operation.HASHING and algorithm in {"MD5", "SHA-1"}:
        terms = (
            "hash functions non-digital signature applications do not require collision resistance"
            if algorithm == "SHA-1"
            else "RFC 6151 MD5 no longer acceptable where collision resistance is required"
        )
        return _Lookup(
            "weak_hash",
            f"{algorithm} {terms}",
            "Hash guidance depends on usage. The scan may not establish the digest's purpose.",
            algorithm,
            operation,
        )
    if algorithm == "MD5" and operation == Operation.AUTHENTICATION:
        return _Lookup(
            "weak_hash",
            "RFC 6151 HMAC-MD5 new protocol design should not be included message authentication",
            "HMAC-MD5 guidance applies to keyed authentication and distinguishes new protocols.",
            algorithm,
            operation,
        )
    if algorithm == "DES":
        return _Lookup(
            "deprecated_cipher",
            "RFC 4772 DES algorithm security considerations AES compulsory backward compatibility",
            "Single DES is weak. Applicability depends on how the cipher is used.",
            algorithm,
            operation,
        )
    if algorithm == "RSA":
        if operation in _SIGNING | {Operation.VERIFICATION}:
            usage = "digital signatures"
        elif operation == Operation.KEY_AGREEMENT:
            usage = "key agreement key transport"
        else:
            usage = "security strength"
        size = str(config.key_size_bits) if config.key_size_bits is not None else ""
        return _Lookup(
            "rsa_key_size",
            f"RSA modulus bits key size 2048 {usage} {size}".rstrip(),
            "Key-size guidance for the cited use. Actual key usage may remain unknown.",
            algorithm,
            operation,
            config.key_size_bits,
        )
    return None


def _qualifies(lookup: _Lookup, chunk: Chunk) -> bool:
    text = " ".join(chunk.text.casefold().split())
    if lookup.topic == "tls_version":
        return (
            chunk.source_id == "rfc-9325"
            and chunk.section_id == "3.1.1"
            and _TLS_REQUIREMENTS[lookup.algorithm].casefold() in text
        )
    if lookup.topic == "weak_hash":
        if lookup.algorithm == "SHA-1":
            return (
                chunk.source_id == _TRANSITIONS
                and "do not require collision resistance" in text
                and bool(re.search(r"sha-\s*1\b.*non-\s*digital-?\s*signature applications", text))
            )
        if chunk.source_id != "rfc-6151":
            return False
        if lookup.operation == Operation.AUTHENTICATION:
            return chunk.section_id == "2.3" and all(
                phrase in text
                for phrase in ("hmac-md5", "new protocol design", "should not be included")
            )
        return chunk.section_id == "2" and _MD5_COLLISION in text
    if lookup.topic == "deprecated_cipher":
        return (
            chunk.source_id == "rfc-4772"
            and chunk.section_id == "9"
            and _DES_COMPATIBILITY in text
            and "aes" in text
        )

    if chunk.source_id == "sp-800-57-pt1-r5":
        sizes = {1024, 2048, lookup.key_bits} - {None}
        return bool(
            "comparable security strengths" in text
            and "(rsa)" in text
            and any(re.search(rf"\bk\s*=\s*{bits}\b", text) for bits in sizes)
        )
    if chunk.source_id == "fips-186-5" and lookup.operation in _SIGNING:
        return (
            "rsa" in text
            and "digital signature" in text
            and "greater than or equal to 2048 bits" in text
        )
    if chunk.source_id != _TRANSITIONS or "2048" not in text:
        return False
    if lookup.operation in _SIGNING | {Operation.VERIFICATION}:
        use = "verification" if lookup.operation == Operation.VERIFICATION else "generation"
        return bool(
            f"digital signature {use}" in text
            and re.search(r"rsa:\s*(?:len\s*\(n\)|(?:the length of )?the modulus)", text)
        )
    if lookup.operation == Operation.KEY_AGREEMENT:
        return "rsa key" in text and "key transport schemes" in text and "disallowed" in text
    return False


def _results(
    index: RetrievalIndex,
    chunks_by_citation: dict[str, list[Chunk]],
    lookup: _Lookup,
    method: Method,
    limit: int,
) -> list[dict]:
    results = []
    for hit in index.search(lookup.query, method, _CANDIDATE_DEPTH):
        # The highest-ranked chunk for a citation may stop just before its requirement.
        # Retain the retrieval rank and use a qualifying passage from that same citation.
        chunks = chunks_by_citation[hit["citation_url"]]
        ranked = next(chunk for chunk in chunks if chunk.id == hit["id"])
        supporting = (
            ranked
            if _qualifies(lookup, ranked)
            else next((chunk for chunk in chunks if _qualifies(lookup, chunk)), None)
        )
        if supporting is None:
            continue
        result = asdict(supporting)
        result["excerpt"] = result.pop("text")
        result["retrieval_rank"] = hit["rank"]
        result["evidence_rank"] = len(results) + 1
        results.append(result)
        if len(results) == limit:
            break
    return results


def finding_context(finding: CryptoFinding) -> AssessmentContext:
    context = next(contexts_for(finding))
    if finding.primitive == Primitive.CERTIFICATE:
        # A subject key size gives no information about the issuer key or actual use.
        return replace(context, operation=Operation.UNKNOWN)
    return context


def evidence_for_findings(
    index: RetrievalIndex,
    findings: list[CryptoFinding],
    method: Method = "bm25",
    limit: int = 5,
) -> dict:
    if method not in METHODS or not 1 <= limit <= _CANDIDATE_DEPTH:
        raise CorpusError("invalid evidence method or limit (expected 1–50 citations)")
    chunks_by_citation: dict[str, list[Chunk]] = defaultdict(list)
    for chunk in index.chunks:
        chunks_by_citation[chunk.citation_url].append(chunk)
    cache: dict[_Lookup, list[dict]] = {}
    rows = []
    for finding in findings:
        row = {
            "finding_id": finding.finding_id,
            "file": finding.file,
            "line": finding.line,
            "column": finding.column,
            "algorithm": finding.algorithm,
            "operation": finding.operation,
            "query": None,
            "results": [],
        }
        context = finding_context(finding)
        lookup = _lookup(context)
        if lookup:
            if lookup not in cache:
                cache[lookup] = _results(index, chunks_by_citation, lookup, method, limit)
            results = cache[lookup]
            row.update(query=lookup.query, topic=lookup.topic, scope=lookup.scope, results=results)
            row["status"] = "matched" if results else "no_qualifying_evidence"
            if not results:
                row["reason"] = "No passage in the first 50 ranked citations matched this use."
        elif context.algorithm == "TLS":
            row["status"] = "no_qualifying_evidence"
            row["reason"] = "Finding lacks a supported explicit TLS version."
        elif context.algorithm in {"MD5", "SHA-1"} and context.operation == Operation.UNKNOWN:
            row.update(
                status="no_qualifying_evidence",
                reason="The report does not distinguish unkeyed hashing from keyed authentication.",
            )
        elif context.algorithm == "SHA-1" and context.operation == Operation.AUTHENTICATION:
            row.update(
                status="no_qualifying_evidence",
                reason="The corpus has no qualified passage for this keyed SHA-1 use.",
            )
        else:
            row.update(
                status="unsupported",
                reason="Finding is outside the supported TLS, weak-hash, DES and RSA profiles.",
            )
        row["role"] = context.role
        if context.algorithm == "TLS":
            row["configured_tls_version"] = context.configuration.configured_tls_version
            row["tls_setting"] = context.configuration.tls_setting
        if context.algorithm == "RSA":
            row["key_size_bits"] = context.configuration.key_size_bits
        rows.append(row)
    return {"schema_version": "1.0", "method": method, "findings": rows}
