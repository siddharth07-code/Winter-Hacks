from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from ._version import __version__
from .dependencies import DeclaredDependency, discover_dependencies
from .ingestion import prepare_repository
from .models import CryptoFinding, Primitive, ScanReport
from .scanner import scan_path

CYCLONEDX_SCHEMA = "https://cyclonedx.org/schema/bom-1.6.schema.json"

_PRIMITIVE_MAP = {
    Primitive.HASH: "hash",
    Primitive.SYMMETRIC: "block-cipher",
    Primitive.ASYMMETRIC: "pke",
    Primitive.SIGNATURE: "signature",
    Primitive.KEY_AGREEMENT: "key-agree",
    Primitive.KEY_DERIVATION: "kdf",
    Primitive.UNKNOWN: "unknown",
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _algorithm_ref(algorithm: str) -> str:
    return f"crypto/algorithm/{_slug(algorithm)}"


def _library_ref(dependency: DeclaredDependency) -> str:
    return f"pkg/{dependency.ecosystem}/{dependency.name}"


def _crypto_ref(finding: CryptoFinding) -> str:
    if finding.primitive == Primitive.PROTOCOL:
        return "crypto/protocol/tls"
    if finding.primitive == Primitive.CERTIFICATE:
        return f"crypto/certificate/{finding.metadata['fingerprint_sha256']}"
    return _algorithm_ref(finding.algorithm)


def _crypto_component(ref: str, findings: list[CryptoFinding]) -> dict[str, Any]:
    representative = findings[0]
    operations = sorted({finding.operation for finding in findings})
    libraries = sorted({finding.library for finding in findings})
    rules = sorted({finding.rule_id for finding in findings})
    occurrences = [
        {
            "bom-ref": f"occurrence/{finding.finding_id}",
            "location": finding.file,
            "line": finding.line,
            "offset": max(finding.column - 1, 0),
            "additionalContext": finding.evidence,
        }
        for finding in findings
    ]
    if representative.primitive == Primitive.PROTOCOL:
        crypto_properties = {"assetType": "protocol", "protocolProperties": {"type": "tls"}}
    elif representative.primitive == Primitive.CERTIFICATE:
        formats = {item.metadata["format"] for item in findings}
        certificate_properties = (
            {"certificateFormat": next(iter(formats))} if len(formats) == 1 else {}
        )
        crypto_properties = {
            "assetType": "certificate",
            "certificateProperties": certificate_properties,
        }
    else:
        crypto_properties = {
            "assetType": "algorithm",
            "algorithmProperties": {"primitive": _PRIMITIVE_MAP[representative.primitive]},
        }
    occurrence_metadata = [
        {
            "name": f"ecdat:occurrence/{finding.finding_id}",
            "value": json.dumps(finding.metadata, sort_keys=True),
        }
        for finding in findings
        if finding.metadata
    ]
    return {
        "type": "cryptographic-asset",
        "name": representative.algorithm,
        "bom-ref": ref,
        "cryptoProperties": crypto_properties,
        "evidence": {"occurrences": occurrences},
        "properties": [
            {"name": "ecdat:risk", "value": representative.risk.value},
            {
                "name": "ecdat:quantum-vulnerable",
                "value": str(representative.quantum_vulnerable).lower(),
            },
            {"name": "ecdat:operations", "value": ",".join(operations)},
            {"name": "ecdat:libraries", "value": ",".join(libraries)},
            {"name": "ecdat:rules", "value": ",".join(rules)},
            *occurrence_metadata,
        ],
    }


def _dependency_component(dependencies: list[DeclaredDependency]) -> dict[str, Any]:
    dependency = dependencies[0]
    manifests = sorted({item.manifest for item in dependencies})
    scopes = sorted({item.scope for item in dependencies})
    constraints = sorted(
        {item.version_constraint for item in dependencies if item.version_constraint}
    )
    properties = [
        {"name": "ecdat:manifests", "value": ",".join(manifests)},
        {"name": "ecdat:scopes", "value": ",".join(scopes)},
        {"name": "ecdat:crypto-relevant", "value": "true"},
    ]
    if constraints:
        properties.append({"name": "ecdat:version-constraints", "value": ",".join(constraints)})
    return {
        "type": "library",
        "name": dependency.name,
        "group": dependency.ecosystem,
        "bom-ref": _library_ref(dependency),
        "properties": properties,
    }


def build_cbom(
    report: ScanReport,
    dependencies: list[DeclaredDependency],
    *,
    application_name: str,
    timestamp: str | None = None,
    serial_number: str | None = None,
) -> dict[str, Any]:
    grouped: dict[str, list[CryptoFinding]] = defaultdict(list)
    for finding in report.findings:
        grouped[_crypto_ref(finding)].append(finding)

    ordered_refs = sorted(grouped, key=lambda ref: (grouped[ref][0].algorithm, ref))
    crypto_components = [_crypto_component(ref, grouped[ref]) for ref in ordered_refs]
    crypto_dependencies = [item for item in dependencies if item.crypto_relevant]
    grouped_dependencies: dict[tuple[str, str], list[DeclaredDependency]] = defaultdict(list)
    for dependency in crypto_dependencies:
        grouped_dependencies[(dependency.ecosystem, dependency.name)].append(dependency)
    library_components = [
        _dependency_component(grouped_dependencies[key]) for key in sorted(grouped_dependencies)
    ]
    components = crypto_components + library_components
    root_ref = f"application/{_slug(application_name)}"
    component_refs = [component["bom-ref"] for component in components]

    return {
        "$schema": CYCLONEDX_SCHEMA,
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": serial_number or f"urn:uuid:{uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": timestamp or datetime.now(UTC).isoformat(),
            "component": {
                "type": "application",
                "name": application_name,
                "bom-ref": root_ref,
            },
            "properties": [
                {"name": "ecdat:scanner-version", "value": __version__},
                {"name": "ecdat:scanned-files", "value": str(report.scanned_files)},
                {"name": "ecdat:findings", "value": str(len(report.findings))},
            ],
        },
        "components": components,
        "dependencies": [
            {"ref": root_ref, "dependsOn": component_refs},
            *({"ref": ref, "dependsOn": []} for ref in component_refs),
        ],
    }


def generate_cbom(target: str | Path, *, application_name: str | None = None) -> dict[str, Any]:
    source = Path(target).expanduser().resolve()
    with prepare_repository(source) as repository:
        report = scan_path(repository.root)
        report.root = str(source)
        dependencies = discover_dependencies(repository.root)
        return build_cbom(
            report,
            dependencies,
            application_name=application_name
            or (source.stem if repository.from_archive else source.name),
        )
