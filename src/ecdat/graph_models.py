from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from .assessment_models import (
    AssessmentConfidence,
    Configuration,
    EvidenceRole,
    MigrationPriority,
    Operation,
    Recommendation,
)


def stable_id(kind: str, *parts: str | int) -> str:
    encoded = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()
    return f"{kind}:{hashlib.sha256(encoded).hexdigest()[:24]}"


class NodeKind(StrEnum):
    FILE = "source_file"
    MODULE = "internal_module"
    LIBRARY = "external_library"
    UNRESOLVED = "unresolved_dependency"
    ALGORITHM = "algorithm"
    PROTOCOL = "protocol"
    OPERATION = "operation"
    CERTIFICATE = "certificate"
    ASSESSMENT = "risk_assessment"


class EdgeKind(StrEnum):
    DEFINED_IN = "defined_in"
    IMPORTS = "imports"
    CONTAINS_OPERATION = "contains_operation"
    CONTAINS_CERTIFICATE = "contains_certificate"
    USES_ALGORITHM = "uses_algorithm"
    CONFIGURES_PROTOCOL = "configures_protocol"
    SUBJECT_KEY = "subject_key_algorithm"
    CERTIFICATE_SIGNATURE = "certificate_signature_algorithm"
    ASSESSED_BY = "assessed_by"


class Resolution(StrEnum):
    CONFIRMED = "confirmed"
    INFERRED = "inferred"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class NodeData:
    label: str
    language: str | None = None
    path: str | None = None
    ecosystem: str | None = None
    operation: str | None = None
    algorithm: str | None = None
    fingerprint_sha256: str | None = None
    finding_id: str | None = None
    occurrence_ref: str | None = None
    assessment_id: str | None = None
    assessment_role: str | None = None
    priority_score: int | None = None
    human_review: bool | None = None


@dataclass(frozen=True, slots=True)
class EdgeEvidence:
    path: str
    line: int
    column: int
    construct: str
    specifier: str | None = None
    aliases: tuple[str, ...] = ()
    relative_level: int = 0
    imported_member: str | None = None
    finding_id: str | None = None
    occurrence_ref: str | None = None
    assessment_id: str | None = None


@dataclass(frozen=True, slots=True)
class EdgeData:
    resolution: Resolution
    confidence: float
    rationale: str
    evidence: EdgeEvidence


@dataclass(frozen=True, slots=True)
class GraphNode:
    id: str
    type: NodeKind
    data: NodeData


@dataclass(frozen=True, slots=True)
class GraphEdge:
    id: str
    source: str
    target: str
    type: EdgeKind
    data: EdgeData


@dataclass(frozen=True, slots=True)
class StrongComponent:
    id: str
    modules: tuple[str, ...]
    cyclic: bool
    cycle_edges: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MigrationStep:
    component_id: str
    modules: tuple[str, ...]
    priority_score: int | None
    prerequisite_components: tuple[str, ...]
    human_review: bool
    review_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ImpactReport:
    subject: str
    evidence_files: tuple[str, ...]
    seed_modules: tuple[str, ...]
    direct_dependencies: tuple[str, ...]
    transitive_dependencies: tuple[str, ...]
    direct_dependents: tuple[str, ...]
    transitive_dependents: tuple[str, ...]
    structural_blast_radius: tuple[str, ...]
    confirmed_structural_dependents: tuple[str, ...]
    unresolved_dependencies: tuple[str, ...]
    unresolved_references: tuple[str, ...]
    runtime_impact: str = "unknown"


@dataclass(frozen=True, slots=True)
class MigrationAssessment:
    assessment_id: str
    role: EvidenceRole
    algorithm: str
    operation: Operation
    priority: MigrationPriority
    confidence: AssessmentConfidence
    recommendations: tuple[Recommendation, ...]
    evidence: EdgeEvidence
    assessment_edge_id: str
    source_modules: tuple[str, ...]
    configuration: Configuration | None = None


@dataclass(frozen=True, slots=True)
class MigrationComponent:
    component_id: str
    assessment_ids: tuple[str, ...]
    prerequisite_components: tuple[str, ...]
    consumer_components: tuple[str, ...]
    import_edges: tuple[str, ...]
    structural_review_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CertificateAction:
    role: EvidenceRole
    assessment_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CertificateWorkItem:
    fingerprint_sha256: str
    actions: tuple[CertificateAction, ...]


@dataclass(frozen=True, slots=True)
class MigrationPlan:
    candidates: tuple[MigrationAssessment, ...]
    monitor: tuple[MigrationAssessment, ...]
    insufficient_evidence: tuple[MigrationAssessment, ...]
    components: tuple[MigrationComponent, ...]
    certificate_work_items: tuple[CertificateWorkItem, ...] = ()
    candidate_work_item_count: int | None = None


@dataclass(frozen=True, slots=True)
class GraphReport:
    schema_version: str
    assessment_policy_version: str
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    strongly_connected_components: tuple[StrongComponent, ...]
    migration_order: tuple[MigrationStep, ...]
    errors: tuple[str, ...]
    impacts: tuple[ImpactReport, ...] = ()
    summary: dict[str, int] = field(default_factory=dict)
    migration_plan: MigrationPlan | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
