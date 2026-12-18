"""Apply scoped, deterministic guidance rules to qualified standards passages."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict, dataclass

from .assessment_context import AssessmentContext
from .assessment_models import EvidenceRole, Operation
from .finding_evidence import evidence_for_findings, finding_context
from .models import REDACTED_SOURCE_EVIDENCE, STRUCTURAL_SOURCE_EVIDENCE, CryptoFinding
from .retrieval import RetrievalIndex
from .retrieval_chunks import Chunk

_TLS_CLAUSE = re.compile(
    r"\b(must not|should not|must|should|may) (negotiate|support) tls (?:version )?(1\.[0-3])\b"
)
_TLS_SETTINGS = {
    "minimum_version": "minimum",
    "maximum_version": "maximum",
    "protocol_version": "explicit selector",
    "enabled_protocol": "enabled protocol entry",
}
_TLS_CHANGE = {
    "minimum_version": "Raise the minimum to a modern TLS version and test peer compatibility.",
    "maximum_version": "Set a modern TLS range that excludes the obsolete version.",
    "protocol_version": "Replace the obsolete protocol selector and verify the enabled versions.",
    "enabled_protocol": "Remove the obsolete entry and verify the remaining enabled versions.",
}
_SIGNING_USES = {"sign", "signing", "signature", "signature_generation"}
_FIPS_MINIMUM = "greater than or equal to 2048 bits"
_FIPS_EXCEPTION = re.compile(
    r"(?:modulus|rsa key)[^.]{0,100}(?:below|less than) 2048 bits "
    r"(?:is|are|may be) (?:allowed|permitted|acceptable)"
)


@dataclass(frozen=True, slots=True)
class _Decision:
    status: str
    reason: str
    action: str


def _review(reason: str, action: str) -> _Decision:
    return _Decision("manual_review", reason, action)


def _observed(finding: CryptoFinding, context: AssessmentContext) -> tuple[dict, list[str]]:
    config = context.configuration
    observed = {
        "algorithm": context.algorithm,
        "scanner_operation": finding.operation,
        "operation": context.operation,
        "library": finding.library,
        "role": context.role,
    }
    if context.algorithm == "TLS":
        observed.update(
            configured_version=config.configured_tls_version,
            setting=config.tls_setting,
            setting_kind=_TLS_SETTINGS.get(config.tls_setting, "unknown"),
            negotiated_version=None,
        )
        return observed, ["Effective enabled versions and negotiated TLS version in deployment."]
    if context.algorithm == "RSA":
        size_status = "unresolved"
        if config.key_size_bits is not None:
            size_status = "explicit"
        elif (
            finding.evidence == REDACTED_SOURCE_EVIDENCE
            or finding.metadata.get("evidence_format") == STRUCTURAL_SOURCE_EVIDENCE
        ):
            size_status = "redacted_or_unavailable"
        observed.update(
            key_size_bits=config.key_size_bits,
            key_size_status=size_status,
            declared_key_usage=config.key_usage,
        )
        unknown = ["Deployment policy, key usage in production, and which keys are deployed."]
        if config.key_size_bits is None:
            unknown.append("Effective RSA modulus length in bits (key_size_bits).")
            if size_status == "redacted_or_unavailable":
                unknown.append("Whether the original source specified a literal size.")
        if context.role == EvidenceRole.CERTIFICATE_SUBJECT:
            unknown.append("Issuer key size and certificate-chain trust.")
        return observed, unknown
    if context.algorithm in {"SHA-1", "MD5"}:
        if context.operation == Operation.AUTHENTICATION:
            return observed, ["Protocol requirements and whether the use is new or legacy."]
        unknown = ["How the digest is used and whether collision resistance is required."]
        if context.operation == Operation.UNKNOWN:
            unknown.append("Whether the operation uses an unkeyed digest or keyed authentication.")
        return observed, unknown
    if context.algorithm == "DES":
        return observed, [
            "Whether the cipher protects new data or reads legacy data, and what limits migration."
        ]
    return observed, ["Runtime context and applicable deployment requirements."]


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def _tls_clauses(text: str, version: str) -> set[tuple[str, str]]:
    return {
        (level.upper(), verb)
        for level, verb, number in _TLS_CLAUSE.findall(text)
        if version == f"TLS {number}"
    }


def _annotate(hit: dict, observed: dict) -> dict:
    text = _normalize(hit["excerpt"])
    source = hit["source_id"]
    algorithm = observed["algorithm"]
    supports = []
    if algorithm == "TLS" and source == "rfc-9325":
        version = observed["configured_version"]
        for level, verb in sorted(_tls_clauses(text, version)):
            supports.append(
                {"level": level, "statement": f"Implementations {level} {verb} {version}."}
            )
        if version == "TLS 1.3" and "if implemented, must prefer to negotiate tls 1.3" in text:
            supports.append(
                {
                    "level": "MUST",
                    "statement": "If implemented, prefer TLS 1.3 over earlier versions.",
                }
            )
    elif algorithm == "MD5" and source == "rfc-6151":
        if observed["operation"] == Operation.AUTHENTICATION:
            supports.append(
                {
                    "level": "advisory",
                    "statement": "The RFC advises against HMAC-MD5 in new protocol designs.",
                }
            )
        else:
            supports.append(
                {
                    "level": "unacceptable_when_collision_resistance_required",
                    "statement": "MD5 is unacceptable for uses that require collision resistance.",
                }
            )
    elif algorithm == "DES" and source == "rfc-4772":
        supports.append(
            {
                "level": "advisory",
                "statement": "Single DES offers little protection against determined attackers. "
                "The RFC identifies AES as stronger and limits its case for DES to compatibility.",
            }
        )
    elif algorithm == "SHA-1" and source == "sp-800-131a-r2":
        if "is acceptable" in text and "do not require collision resistance" in text:
            supports.append(
                {
                    "level": "acceptable_with_conditions",
                    "statement": "SHA-1 is acceptable for non-signature uses that do not require "
                    "collision resistance.",
                }
            )
    elif algorithm == "RSA":
        if source == "fips-186-5":
            if _FIPS_MINIMUM in text:
                size = "an even modulus length" if "even integer" in text else "a modulus length"
                supports.append(
                    {
                        "level": "requirement",
                        "statement": f"The RSA signing profile sets {size} of at least 2048 bits.",
                    }
                )
            if _FIPS_EXCEPTION.search(text):
                supports.append(
                    {
                        "level": "permitted",
                        "statement": "The passage permits a modulus below 2048 bits.",
                    }
                )
        elif source == "sp-800-57-pt1-r5":
            supports.append(
                {
                    "level": "reference",
                    "statement": "The table compares estimated security strengths for key sizes.",
                }
            )
        elif source == "sp-800-131a-r2":
            if observed["operation"] == Operation.KEY_AGREEMENT:
                supports.append(
                    {
                        "level": "scope_specific",
                        "statement": "The passage limits scoped RSA key agreement and transport.",
                    }
                )
            elif "len(n) < 2048" in text and "digital signature generation" in text:
                supports.append(
                    {
                        "level": "disallowed",
                        "statement": "RSA signature generation disallows moduli below 2048 bits.",
                    }
                )
            else:
                supports.append(
                    {
                        "level": "scope_specific",
                        "statement": "The passage distinguishes signature generation and legacy "
                        "verification by RSA size.",
                    }
                )
    return {**hit, "supports": supports}


def _tls_decision(observed: dict, current: list[dict]) -> _Decision:
    version = observed["configured_version"]
    setting = observed["setting"]
    if version in {"TLS 1.0", "TLS 1.1"} and setting in _TLS_CHANGE:
        if any(
            ("MUST NOT", "negotiate") in _tls_clauses(_normalize(hit["excerpt"]), version)
            for hit in current
        ):
            return _Decision("recommendation", "obsolete_tls_setting", _TLS_CHANGE[setting])
    checks = {
        "minimum_version": "Verify the effective minimum and peer support for the allowed range.",
        "maximum_version": "Check whether the version ceiling excludes a newer supported protocol.",
        "protocol_version": "Verify which versions the provider enables for this selector.",
        "enabled_protocol": "Verify the full enabled list and which versions peers can negotiate.",
    }
    return _review(
        "tls_applicability",
        checks.get(
            setting, "Identify what the TLS setting controls and check the enabled versions."
        ),
    )


def _rsa_decision(observed: dict, current: list[dict]) -> _Decision:
    operation = observed["operation"]
    bits = observed["key_size_bits"]
    explicit_signing = operation == Operation.SIGNING or (
        operation == Operation.KEY_GENERATION and observed["declared_key_usage"] in _SIGNING_USES
    )
    fips = [hit for hit in current if hit["source_id"] == "fips-186-5"]
    if explicit_signing and fips:
        even_required = any("even integer" in _normalize(hit["excerpt"]) for hit in fips)
        if bits < 2048 or (even_required and bits % 2):
            size = "an even modulus length" if even_required else "a modulus length"
            return _Decision(
                "recommendation",
                "rsa_signature_size_requirement",
                f"If FIPS 186-5 applies, use an RSA signing key with {size} of at least 2048 bits.",
            )
        return _review(
            "rsa_other_requirements_unknown",
            "Check the other requirements of the signature profile and deployment policy.",
        )
    return _review(
        "rsa_usage_or_profile_unknown",
        "Confirm whether the key is used for signing, legacy verification, or key establishment. "
        "Check the size against the guidance for that use.",
    )


def _decide(row: dict, observed: dict, evidence: list[dict], conflicts: list[dict]) -> _Decision:
    if observed["algorithm"] == "RSA" and observed.get("key_size_bits") is None:
        action = (
            "Check an authorized local scan or key inventory for RSA modulus length in bits."
            if observed["key_size_status"] == "redacted_or_unavailable"
            else "Check configuration or key metadata for the RSA modulus length in bits."
        )
        return _review("rsa_size_unknown", action)
    if row["status"] != "matched":
        if observed["algorithm"] in {"SHA-1", "MD5"}:
            if observed["operation"] == Operation.UNKNOWN:
                return _review(
                    "hash_operation_unknown",
                    "Check an authorized local scan to distinguish unkeyed hashing from keyed "
                    "authentication before applying digest guidance.",
                )
            if observed["operation"] == Operation.AUTHENTICATION:
                return _review(
                    row["status"],
                    "Identify the authentication protocol and check guidance for its keyed hash.",
                )
            return _review(
                row["status"],
                "Identify the digest operation and purpose, then consult guidance for that use.",
            )
        return _review(
            row["status"], "Review the source and identify an applicable current standard."
        )
    if conflicts:
        return _review(
            "conflicting_evidence",
            "Reconcile the opposing clauses against the full publication and applicable updates.",
        )
    current = [hit for hit in evidence if hit["status"] == "final" and hit["supports"]]
    if not current:
        reason = (
            "superseded_evidence"
            if all(hit["status"] == "superseded" for hit in evidence)
            else "inconclusive_evidence"
        )
        return _review(
            reason,
            "Check the successor or current guidance before changing this setting or algorithm.",
        )
    if observed["algorithm"] == "TLS":
        return _tls_decision(observed, current)
    if observed["algorithm"] == "RSA":
        return _rsa_decision(observed, current)
    if observed["algorithm"] == "DES":
        if observed["operation"] == Operation.ENCRYPTION:
            return _Decision(
                "recommendation",
                "deprecated_des_encryption",
                "Replace single DES for new encryption with an approved modern cipher such as AES. "
                "Choose a mode for the application. Test compatibility and legacy data handling.",
            )
        return _review(
            "des_use_case_unknown",
            "Trace the DES cipher to confirm whether it encrypts new data or reads legacy data. "
            "Review dependencies and compatibility before changing the cipher.",
        )
    if observed["operation"] == Operation.AUTHENTICATION:
        return _review(
            "hash_authentication_context_unknown",
            "Check whether this authentication code is part of a new protocol or a legacy "
            "compatibility path before changing the MAC.",
        )
    return _review(
        "hash_use_case_unknown",
        "Trace the digest's consumers and check whether the use requires collision resistance "
        "before deciding how to replace or retain the hash.",
    )


def _conflicts(
    chunks_by_citation: dict[str, list[Chunk]], observed: dict, evidence: list[dict]
) -> list[dict]:
    """Check for opposing direct clauses in the citation and its sibling chunks."""
    conflicts = []
    for hit in evidence:
        if hit["status"] != "final":
            continue
        chunks = [
            chunk
            for chunk in chunks_by_citation[hit["citation_url"]]
            if chunk.sha256 == hit["sha256"]
        ]
        if observed["algorithm"] == "TLS" and hit["source_id"] == "rfc-9325":
            version = observed["configured_version"]
            candidates = [
                (chunk, _tls_clauses(_normalize(chunk.text), version)) for chunk in chunks
            ]
            assertions = set().union(*(clauses for _, clauses in candidates))
            verbs = {verb for level, verb in assertions if level.endswith(" NOT")} & {
                verb for level, verb in assertions if not level.endswith(" NOT")
            }
            opposing = [chunk for chunk, clauses in candidates if verbs & {v for _, v in clauses}]
        elif observed["algorithm"] == "RSA" and hit["source_id"] == "fips-186-5":
            opposing = [chunk for chunk in chunks if _FIPS_EXCEPTION.search(_normalize(chunk.text))]
        else:
            continue
        for chunk in opposing:
            entry = asdict(chunk)
            entry["excerpt"] = entry.pop("text")
            conflicts.append(_annotate(entry, observed))
    return conflicts


def guidance_for_findings(index: RetrievalIndex, findings: list[CryptoFinding]) -> dict:
    report = evidence_for_findings(index, findings, limit=50)
    chunks_by_citation: dict[str, list[Chunk]] = defaultdict(list)
    for chunk in index.chunks:
        chunks_by_citation[chunk.citation_url].append(chunk)
    rows = []
    for finding, row in zip(findings, report["findings"], strict=True):
        observed, unknowns = _observed(finding, finding_context(finding))
        evidence = [_annotate(hit, observed) for hit in row["results"]]
        conflicts = _conflicts(chunks_by_citation, observed, evidence)
        decision = _decide(row, observed, evidence, conflicts)
        rows.append(
            {
                "finding_id": row["finding_id"],
                "file": row["file"],
                "line": row["line"],
                "column": row["column"],
                "observation": observed,
                "evidence_status": row["status"],
                "evidence_reason": row.get("reason"),
                "evidence": evidence,
                "conflicting_evidence": conflicts,
                "unknowns": unknowns,
                **asdict(decision),
            }
        )
    return {"schema_version": "1.0", "method": report["method"], "findings": rows}
