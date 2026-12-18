from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

REDACTED_SOURCE_EVIDENCE = "Source excerpt omitted by the local API."
STRUCTURAL_SOURCE_EVIDENCE = "structural-v1"


class RiskLevel(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFORMATIONAL = "informational"


class Primitive(StrEnum):
    HASH = "hash"
    SYMMETRIC = "symmetric"
    ASYMMETRIC = "asymmetric"
    SIGNATURE = "signature"
    KEY_AGREEMENT = "key_agreement"
    KEY_DERIVATION = "key_derivation"
    PROTOCOL = "protocol"
    CERTIFICATE = "certificate"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class CryptoFinding:
    schema_version: str
    finding_id: str
    file: str
    line: int
    column: int
    language: str
    library: str
    operation: str
    primitive: Primitive
    algorithm: str
    risk: RiskLevel
    quantum_vulnerable: bool
    confidence: float
    evidence: str
    rule_id: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ScanReport:
    root: str
    findings: list[CryptoFinding]
    scanned_files: int
    skipped_files: int
    errors: list[str]
    generated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    schema_version: str = "1.0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "root": self.root,
            "summary": {
                "scanned_files": self.scanned_files,
                "skipped_files": self.skipped_files,
                "errors": len(self.errors),
                "findings": len(self.findings),
            },
            "findings": [finding.to_dict() for finding in self.findings],
            "errors": self.errors,
        }

    @classmethod
    def empty(cls, root: Path) -> ScanReport:
        return cls(str(root), [], 0, 0, [])
