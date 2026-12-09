from __future__ import annotations

from pathlib import Path

from .assessment_context import AssessmentContext, contexts_for
from .assessment_models import AssessmentReport, EvidenceReference, FindingAssessment
from .migration import recommendations_for
from .models import CryptoFinding, ScanReport
from .risk_policy import (
    POLICY_VERSION,
    assess_classical,
    assess_quantum,
    assessment_confidence,
    migration_priority,
)
from .scanner import scan_path


def _assess(finding: CryptoFinding, context: AssessmentContext) -> FindingAssessment:
    evidence = EvidenceReference(
        finding.finding_id,
        f"occurrence/{finding.finding_id}",
        finding.file,
        finding.line,
        finding.column,
        finding.rule_id,
        finding.language,
        finding.library,
        finding.operation,
        finding.evidence,
    )
    classical = assess_classical(context)
    quantum = assess_quantum(context)
    recommendations = recommendations_for(context, classical)
    confidence = assessment_confidence(
        context, classical, finding.confidence, any(item.human_review for item in recommendations)
    )
    return FindingAssessment(
        evidence=evidence,
        role=context.role,
        algorithm=context.algorithm,
        operation=context.operation,
        configuration=context.configuration,
        classical=classical,
        quantum=quantum,
        priority=migration_priority(context, classical, quantum),
        confidence=confidence,
        recommendations=recommendations,
    )


def assess_report(report: ScanReport) -> AssessmentReport:
    assessments = [
        _assess(finding, context)
        for finding in report.findings
        for context in contexts_for(finding)
    ]
    assessments.sort(
        key=lambda item: (
            -item.priority.score,
            item.evidence.file,
            item.evidence.line,
            item.evidence.column,
            item.evidence.finding_id,
            item.role,
        )
    )
    return AssessmentReport(
        schema_version="1.0",
        policy_version=POLICY_VERSION,
        scanned_files=report.scanned_files,
        skipped_files=report.skipped_files,
        findings=len(report.findings),
        scan_errors=tuple(sorted(report.errors)),
        assessments=tuple(assessments),
    )


def assess_path(target: str | Path) -> AssessmentReport:
    return assess_report(scan_path(target, include_certificate_key_sizes=True))
