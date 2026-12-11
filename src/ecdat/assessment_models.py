from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any


class Operation(StrEnum):
    HASHING = "hashing"
    AUTHENTICATION = "authentication"
    ENCRYPTION = "encryption"
    DECRYPTION = "decryption"
    CIPHER = "cipher"
    SIGNING = "signing"
    VERIFICATION = "verification"
    SIGNATURE = "signature"
    KEY_GENERATION = "key_generation"
    KEY_AGREEMENT = "key_agreement"
    KEY_IMPORT = "key_import"
    KEY_DERIVATION = "key_derivation"
    CONFIGURATION = "configuration"
    UNKNOWN = "unknown"


class EvidenceRole(StrEnum):
    SOURCE = "source"
    CERTIFICATE_SUBJECT = "certificate_subject_key"
    CERTIFICATE_SIGNATURE = "certificate_signature"


class ClassicalRisk(StrEnum):
    UNKNOWN = "unknown"
    INFORMATIONAL = "informational"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class QuantumExposure(StrEnum):
    UNKNOWN = "unknown"
    SUSCEPTIBLE = "susceptible"
    REDUCED_MARGIN = "reduced_margin"
    POST_QUANTUM_DESIGN = "post_quantum_design"


class ConfidenceLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class UrgencyLevel(StrEnum):
    IMMEDIATE = "immediate"
    HIGH = "high"
    PLANNED = "planned"
    MONITOR = "monitor"


@dataclass(frozen=True, slots=True)
class EvidenceReference:
    finding_id: str
    occurrence_ref: str
    file: str
    line: int
    column: int
    rule_id: str
    language: str
    library: str
    reported_operation: str
    excerpt: str


@dataclass(frozen=True, slots=True)
class Configuration:
    key_size_bits: int | None = None
    key_usage: str | None = None
    named_curve: str | None = None
    cipher_mode: str | None = None
    padding: str | None = None
    signature_hash: str | None = None
    tls_setting: str | None = None
    configured_tls_version: str | None = None
    negotiated_tls_version: str | None = None
    certificate_ca: bool | None = None
    certificate_path_length: int | None = None
    certificate_key_usage: tuple[str, ...] | None = None
    signature_mgf_hash: str | None = None
    signature_salt_length: int | None = None


@dataclass(frozen=True, slots=True)
class RiskRating:
    level: ClassicalRisk
    rationale: str


@dataclass(frozen=True, slots=True)
class ClassicalAssessment:
    algorithm: RiskRating
    configuration: RiskRating


@dataclass(frozen=True, slots=True)
class QuantumAssessment:
    exposure: QuantumExposure
    rationale: str


@dataclass(frozen=True, slots=True)
class AssessmentConfidence:
    level: ConfidenceLevel
    finding_confidence: float
    human_review: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MigrationPriority:
    level: UrgencyLevel
    score: int
    classical_points: int
    quantum_points: int
    operation_points: int


@dataclass(frozen=True, slots=True)
class StandardReference:
    identifier: str
    url: str


@dataclass(frozen=True, slots=True)
class Recommendation:
    action: str
    alternatives: tuple[str, ...]
    rationale: str
    prerequisites: tuple[str, ...]
    references: tuple[StandardReference, ...]
    human_review: bool = False


@dataclass(frozen=True, slots=True)
class FindingAssessment:
    evidence: EvidenceReference
    role: EvidenceRole
    algorithm: str
    operation: Operation
    configuration: Configuration
    classical: ClassicalAssessment
    quantum: QuantumAssessment
    priority: MigrationPriority
    confidence: AssessmentConfidence
    recommendations: tuple[Recommendation, ...]


@dataclass(frozen=True, slots=True)
class AssessmentReport:
    schema_version: str
    policy_version: str
    scanned_files: int
    skipped_files: int
    findings: int
    scan_errors: tuple[str, ...]
    assessments: tuple[FindingAssessment, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "policy_version": self.policy_version,
            "summary": {
                "scanned_files": self.scanned_files,
                "skipped_files": self.skipped_files,
                "findings": self.findings,
                "assessments": len(self.assessments),
                "human_review": sum(item.confidence.human_review for item in self.assessments),
                "errors": len(self.scan_errors),
            },
            "scan_errors": list(self.scan_errors),
            "assessments": [asdict(item) for item in self.assessments],
        }
