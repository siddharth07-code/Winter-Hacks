from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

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
    Primitive.KEY_DERIVATION: "kdf",
    Primitive.UNKNOWN: "unknown",
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _algorithm_ref(algorithm: str) -> str:
    return f"crypto/algorithm/{_slug(algorithm)}"


def _library_ref(dependency: DeclaredDependency) -> str:
    return f"pkg/{dependency.ecosystem}/{dependency.name}"


def _algorithm_component(algorithm: str, findings: list[CryptoFinding]) -> dict[str, Any]:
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
    return {
        "type": "cryptographic-asset",
        "name": algorithm,
        "bom-ref": _algorithm_ref(algorithm),
        "cryptoProperties": {
            "assetType": "algorithm",
            "algorithmProperties": {
                "primitive": _PRIMITIVE_MAP[representative.primitive],
            },
        },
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
        grouped[finding.algorithm].append(finding)

    algorithm_components = [_algorithm_component(name, grouped[name]) for name in sorted(grouped)]
    crypto_dependencies = [item for item in dependencies if item.crypto_relevant]
    grouped_dependencies: dict[tuple[str, str], list[DeclaredDependency]] = defaultdict(list)
    for dependency in crypto_dependencies:
        grouped_dependencies[(dependency.ecosystem, dependency.name)].append(dependency)
    library_components = [
        _dependency_component(grouped_dependencies[key]) for key in sorted(grouped_dependencies)
    ]
    components = algorithm_components + library_components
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
                {"name": "ecdat:scanner-version", "value": "0.1.0"},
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
