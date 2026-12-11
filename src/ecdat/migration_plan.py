from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from .assessment_models import ConfidenceLevel, EvidenceRole, FindingAssessment, UrgencyLevel
from .graph_analysis import GraphAnalysis
from .graph_models import (
    CertificateAction,
    CertificateWorkItem,
    EdgeKind,
    GraphEdge,
    MigrationAssessment,
    MigrationComponent,
    MigrationPlan,
    MigrationStep,
    StrongComponent,
)
from .risk_policy import insecure_rsa_key_size


def _reachable(roots: set[str], links: dict[str, tuple[str, ...]]) -> set[str]:
    seen = set(roots)
    pending = list(roots)
    while pending:
        for neighbor in links.get(pending.pop(), ()):
            if neighbor not in seen:
                seen.add(neighbor)
                pending.append(neighbor)
    return seen


def build_migration_plan(
    assessments: Iterable[FindingAssessment],
    analysis: GraphAnalysis,
    components: tuple[StrongComponent, ...],
    order: tuple[MigrationStep, ...],
    edges: Iterable[GraphEdge],
) -> MigrationPlan:
    component_for = {module: group.id for group in components for module in group.modules}
    cyclic = {group.id for group in components if group.cyclic}
    assessment_edges = {}
    imports_by_component: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge.type == EdgeKind.ASSESSED_BY:
            assessment_edges[edge.data.evidence.assessment_id] = edge
        elif edge.type == EdgeKind.IMPORTS and edge.source in component_for:
            source = component_for[edge.source]
            target = component_for.get(edge.target)
            imports_by_component[source].append(edge.id)
            if target is not None and source != target:
                imports_by_component[target].append(edge.id)

    candidates, monitor, insufficient = [], [], []
    by_component: dict[str, list[str]] = defaultdict(list)
    shared_ownership: set[str] = set()
    certificate_actions: dict[str, dict[EvidenceRole, list[str]]] = {}
    candidate_certificates: set[str] = set()
    source_candidate_count = 0
    for item in sorted(
        assessments,
        key=lambda item: (
            -item.priority.score,
            item.evidence.file,
            item.evidence.line,
            item.evidence.column,
            item.evidence.finding_id,
            item.role,
        ),
    ):
        ref = item.evidence
        assessment_id = f"{ref.finding_id}/{item.role}"
        edge = assessment_edges[assessment_id]
        modules = analysis.source_modules(ref.file)
        entry = MigrationAssessment(
            assessment_id,
            item.role,
            item.algorithm,
            item.operation,
            item.priority,
            item.confidence,
            item.recommendations,
            edge.data.evidence,
            edge.id,
            modules,
            item.configuration if item.role != EvidenceRole.SOURCE else None,
        )
        fingerprint = analysis.nodes[edge.source].data.fingerprint_sha256
        if fingerprint:
            certificate_actions.setdefault(fingerprint, {}).setdefault(item.role, []).append(
                assessment_id
            )
        known_insecure_subject = (
            item.role == EvidenceRole.CERTIFICATE_SUBJECT
            and insecure_rsa_key_size(
                item.algorithm,
                item.configuration.key_size_bits,
            )
        )
        if item.confidence.level == ConfidenceLevel.LOW and not known_insecure_subject:
            insufficient.append(entry)
        elif item.priority.level == UrgencyLevel.MONITOR:
            monitor.append(entry)
        else:
            candidates.append(entry)
            if fingerprint:
                candidate_certificates.add(fingerprint)
            else:
                source_candidate_count += 1
            for component in sorted({component_for[module] for module in modules}):
                by_component[component].append(assessment_id)
                if len(modules) > 1:
                    shared_ownership.add(component)

    prerequisites = {step.component_id: step.prerequisite_components for step in order}
    reverse: dict[str, list[str]] = defaultdict(list)
    for consumer, dependencies in prerequisites.items():
        for dependency in dependencies:
            reverse[dependency].append(consumer)
    consumers = {component: tuple(sorted(incoming)) for component, incoming in reverse.items()}
    seeds = set(by_component)
    relevant = _reachable(seeds, prerequisites) | _reachable(seeds, consumers)

    context = []
    for step in order:
        component = step.component_id
        if component not in relevant:
            continue
        reasons = []
        if component in cyclic:
            reasons.append("Dependency cycle requires joint review.")
        if any(module in analysis.inferred_sources for module in step.modules):
            reasons.append("One or more import relationships are inferred.")
        if any(analysis.unresolved.get(module) for module in step.modules):
            reasons.append("Unresolved imports may hide additional constraints.")
        if component in shared_ownership:
            reasons.append("A finding's source file defines multiple modules; confirm ownership.")
        context.append(
            MigrationComponent(
                component,
                tuple(by_component.get(component, ())),
                tuple(key for key in prerequisites[component] if key in relevant),
                tuple(key for key in consumers.get(component, ()) if key in relevant),
                tuple(sorted(imports_by_component.get(component, ()))),
                tuple(reasons),
            )
        )
    work_items = tuple(
        CertificateWorkItem(
            fingerprint,
            tuple(CertificateAction(role, tuple(ids)) for role, ids in sorted(actions.items())),
        )
        for fingerprint, actions in certificate_actions.items()
    )
    return MigrationPlan(
        tuple(candidates),
        tuple(monitor),
        tuple(insufficient),
        tuple(context),
        work_items,
        source_candidate_count + len(candidate_certificates),
    )
