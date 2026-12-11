from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path

import networkx as nx

from .assessment import assess_report
from .assessment_models import EvidenceRole
from .graph_analysis import GraphAnalysis
from .graph_imports import ImportIntent
from .graph_inputs import GraphInputs, GraphLimitError, GraphLimits, collect_inputs
from .graph_models import (
    EdgeData,
    EdgeEvidence,
    EdgeKind,
    GraphEdge,
    GraphNode,
    GraphReport,
    NodeData,
    NodeKind,
    Resolution,
    stable_id,
)
from .graph_resolution import ImportResolver, ImportTarget
from .ingestion import prepare_repository
from .migration_plan import build_migration_plan
from .models import Primitive

_RESOLUTION_CONFIDENCE = {
    Resolution.CONFIRMED: 1.0,
    Resolution.INFERRED: 0.65,
    Resolution.UNRESOLVED: 0.0,
}
_XML_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _file_id(path: str) -> str:
    return stable_id("file", path)


class _GraphBuilder:
    def __init__(self, limits: GraphLimits) -> None:
        self.graph = nx.MultiDiGraph()
        self.limits = limits
        self.edge_count = 0

    def node(self, node_id: str, kind: NodeKind, data: NodeData) -> None:
        if node_id not in self.graph:
            if len(self.graph) >= self.limits.max_nodes:
                raise GraphLimitError("graph node limit exceeded")
            self.graph.add_node(node_id, node=GraphNode(node_id, kind, data))

    def edge(
        self,
        source: str,
        target: str,
        kind: EdgeKind,
        evidence: EdgeEvidence,
        reason: str,
        status: Resolution = Resolution.CONFIRMED,
        confidence: float | None = None,
    ) -> None:
        edge_id = stable_id(
            "edge",
            source,
            target,
            kind,
            evidence.path,
            evidence.line,
            evidence.column,
            evidence.construct,
            evidence.specifier or "",
            evidence.relative_level,
            evidence.imported_member or "",
            evidence.finding_id or "",
            evidence.assessment_id or "",
        )
        if not self.graph.has_edge(source, target, edge_id):
            if source not in self.graph or target not in self.graph:
                raise ValueError("graph edge references an unknown node")
            if self.edge_count >= self.limits.max_edges:
                raise GraphLimitError("graph edge limit exceeded")
            self.edge_count += 1
        edge = GraphEdge(
            edge_id,
            source,
            target,
            kind,
            EdgeData(
                status,
                _RESOLUTION_CONFIDENCE[status] if confidence is None else confidence,
                reason,
                evidence,
            ),
        )
        self.graph.add_edge(source, target, key=edge.id, edge=edge)

    def import_edge(
        self, source: str, target: ImportTarget, path: str, intent: ImportIntent
    ) -> None:
        if target.kind != NodeKind.MODULE:
            self.node(target.id, target.kind, NodeData(target.label, ecosystem=target.ecosystem))
        self.edge(
            source,
            target.id,
            EdgeKind.IMPORTS,
            EdgeEvidence(
                path,
                intent.line,
                intent.column,
                intent.construct,
                intent.specifier,
                intent.aliases,
                intent.relative_level,
                intent.member,
            ),
            target.rationale,
            target.status,
        )


def build_graph(
    inputs: GraphInputs, limits: GraphLimits, subjects: tuple[str, ...] = ()
) -> GraphReport:
    builder = _GraphBuilder(limits)
    resolver = ImportResolver(inputs)
    for unit in inputs.sources:
        file_id = _file_id(unit.path)
        builder.node(file_id, NodeKind.FILE, NodeData(unit.path, unit.language, unit.path))
        for module in resolver.modules[unit.path]:
            builder.node(
                module.id,
                NodeKind.MODULE,
                NodeData(
                    module.name,
                    module.language,
                    unit.path if module.language != "go" else None,
                ),
            )
            builder.edge(
                module.id,
                file_id,
                EdgeKind.DEFINED_IN,
                EdgeEvidence(unit.path, 1, 1, "source_unit"),
                "File contributes to this module.",
            )
    for path in inputs.certificates:
        builder.node(_file_id(path), NodeKind.FILE, NodeData(path, "x509", path))
    for unit in inputs.sources:
        for intent in unit.imports:
            target = resolver.resolve(unit, intent)
            for module in resolver.modules[unit.path]:
                builder.import_edge(module.id, target, unit.path, intent)

    assessment = assess_report(inputs.scan)
    scores: dict[str, int] = {}
    findings = {finding.finding_id: finding for finding in inputs.scan.findings}
    for item in assessment.assessments:
        ref = item.evidence
        finding = findings[ref.finding_id]
        file_id = _file_id(ref.file)
        occurrence = EdgeEvidence(
            ref.file,
            ref.line,
            ref.column,
            ref.reported_operation,
            finding_id=ref.finding_id,
            occurrence_ref=ref.occurrence_ref,
        )
        if finding.primitive == Primitive.CERTIFICATE:
            fingerprint = finding.metadata["fingerprint_sha256"]
            origin = stable_id("certificate", fingerprint)
            builder.node(
                origin,
                NodeKind.CERTIFICATE,
                NodeData(f"X.509 {fingerprint[:12]}", fingerprint_sha256=fingerprint),
            )
            builder.edge(
                file_id,
                origin,
                EdgeKind.CONTAINS_CERTIFICATE,
                occurrence,
                "The scanner parsed a local certificate occurrence.",
                confidence=finding.confidence,
            )
            crypto_edge = (
                EdgeKind.SUBJECT_KEY
                if item.role == EvidenceRole.CERTIFICATE_SUBJECT
                else EdgeKind.CERTIFICATE_SIGNATURE
            )
        else:
            origin = stable_id("operation", ref.finding_id)
            builder.node(
                origin,
                NodeKind.OPERATION,
                NodeData(
                    f"{item.algorithm} · {item.operation}",
                    ref.language,
                    ref.file,
                    operation=item.operation,
                    algorithm=item.algorithm,
                    finding_id=ref.finding_id,
                    occurrence_ref=ref.occurrence_ref,
                ),
            )
            builder.edge(
                file_id,
                origin,
                EdgeKind.CONTAINS_OPERATION,
                occurrence,
                "The scanner recorded a cryptographic occurrence.",
                confidence=finding.confidence,
            )
            crypto_edge = (
                EdgeKind.CONFIGURES_PROTOCOL
                if finding.primitive == Primitive.PROTOCOL
                else EdgeKind.USES_ALGORITHM
            )
        kind = NodeKind.PROTOCOL if finding.primitive == Primitive.PROTOCOL else NodeKind.ALGORITHM
        algorithm = stable_id(kind, item.algorithm)
        builder.node(algorithm, kind, NodeData(item.algorithm, algorithm=item.algorithm))
        builder.edge(
            origin,
            algorithm,
            crypto_edge,
            occurrence,
            "The assessment identifies the algorithm or protocol for this evidence role.",
            confidence=finding.confidence,
        )
        assessment_id = f"{ref.finding_id}/{item.role}"
        assessment_node = stable_id("assessment", assessment_id)
        builder.node(
            assessment_node,
            NodeKind.ASSESSMENT,
            NodeData(
                f"{item.algorithm} · {item.role}",
                ref.language,
                ref.file,
                operation=item.operation,
                algorithm=item.algorithm,
                finding_id=ref.finding_id,
                occurrence_ref=ref.occurrence_ref,
                assessment_id=assessment_id,
                assessment_role=item.role,
                priority_score=item.priority.score,
                human_review=item.confidence.human_review,
            ),
        )
        builder.edge(
            origin,
            assessment_node,
            EdgeKind.ASSESSED_BY,
            EdgeEvidence(
                ref.file,
                ref.line,
                ref.column,
                ref.reported_operation,
                finding_id=ref.finding_id,
                occurrence_ref=ref.occurrence_ref,
                assessment_id=assessment_id,
            ),
            "A deterministic assessment exists for this finding and role.",
        )
        for module in resolver.modules.get(ref.file, ()):
            scores[module.id] = max(scores.get(module.id, 0), item.priority.score)

    analysis = GraphAnalysis(builder.graph)
    components, migration = analysis.migration(scores)
    nodes = tuple(sorted(analysis.nodes.values(), key=lambda node: node.id))
    edges = tuple(
        sorted(
            (attrs["edge"] for _, _, attrs in builder.graph.edges(data=True)),
            key=lambda edge: edge.id,
        )
    )
    impacts = tuple(analysis.impact(subject) for subject in subjects)
    impacts = tuple(
        sorted(
            {impact.subject: impact for impact in impacts}.values(),
            key=lambda impact: impact.subject,
        )
    )
    return GraphReport(
        "1.0",
        assessment.policy_version,
        nodes,
        edges,
        components,
        migration,
        tuple(sorted(inputs.scan.errors)),
        impacts,
        {
            "nodes": len(nodes),
            "edges": len(edges),
            "source_files": sum(node.type == NodeKind.FILE for node in nodes),
            "internal_modules": len(analysis.modules),
            "external_libraries": sum(node.type == NodeKind.LIBRARY for node in nodes),
            "unresolved_imports": sum(
                edge.data.resolution == Resolution.UNRESOLVED for edge in edges
            ),
            "inferred_imports": sum(edge.data.resolution == Resolution.INFERRED for edge in edges),
            "confirmed_imports": sum(
                edge.type == EdgeKind.IMPORTS and edge.data.resolution == Resolution.CONFIRMED
                for edge in edges
            ),
            "findings": len(findings),
            "assessments": len(assessment.assessments),
            "cyclic_components": sum(component.cyclic for component in components),
            "errors": len(inputs.scan.errors),
        },
        build_migration_plan(assessment.assessments, analysis, components, migration, edges),
    )


def graph_path(
    target: str | Path, *, impact: str | Iterable[str] = (), limits: GraphLimits | None = None
) -> GraphReport:
    effective_limits = limits or GraphLimits()
    subjects = []
    for selector in (impact,) if isinstance(impact, str) else impact:
        subjects.append(selector)
        if len(subjects) > effective_limits.max_impact_subjects:
            raise GraphLimitError("graph impact subject limit exceeded")
    with prepare_repository(target, limits=effective_limits.ingestion) as repository:
        inputs = collect_inputs(repository.root, effective_limits)
    return build_graph(inputs, effective_limits, tuple(sorted(set(subjects))))


def graphml(report: GraphReport) -> str:
    graph = nx.MultiDiGraph(schema_version=report.schema_version)
    for node in report.nodes:
        graph.add_node(
            node.id,
            kind=node.type.value,
            label=_XML_UNSAFE.sub("\ufffd", node.data.label),
            data=json.dumps(asdict(node.data), sort_keys=True),
        )
    for edge in report.edges:
        graph.add_edge(
            edge.source,
            edge.target,
            key=edge.id,
            kind=edge.type.value,
            resolution=edge.data.resolution.value,
            confidence=edge.data.confidence,
            data=json.dumps(asdict(edge.data), sort_keys=True),
        )
    return "\n".join(nx.generate_graphml(graph, prettyprint=True)) + "\n"
