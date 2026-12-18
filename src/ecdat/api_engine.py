from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import TypeAdapter

from .api_models import (
    ApiSettings,
    Artifact,
    AssessmentResponse,
    CbomResponse,
    Diagnostic,
    FindingsResponse,
)
from .assessment import assess_report
from .cbom import build_cbom
from .dependencies import discover_dependencies
from .graph import build_graph
from .graph_inputs import GraphLimitError, GraphLimits, collect_inputs
from .graph_models import GraphReport
from .ingestion import (
    IngestionLimits,
    RepositoryIngestionError,
    RepositoryLimitError,
    prepare_repository,
)
from .models import REDACTED_SOURCE_EVIDENCE, ScanReport
from .public_evidence import public_finding

_SAFE_CONSTRAINT = re.compile(r"[A-Za-z0-9<>=!~.*+_, -]{1,128}")
_SERIALIZERS = {
    Artifact.FINDINGS: TypeAdapter(FindingsResponse),
    Artifact.ASSESSMENT: TypeAdapter(AssessmentResponse),
    Artifact.GRAPH: TypeAdapter(GraphReport),
    Artifact.CBOM: TypeAdapter(CbomResponse),
}


@dataclass(frozen=True, slots=True)
class JobOutcome:
    reports: dict[Artifact, bytes]
    diagnostics: tuple[Diagnostic, ...] = ()


def failed_outcome(code: str, message: str) -> JobOutcome:
    return JobOutcome({}, (Diagnostic(code=code, message=message),))


def _public_scan(scan: ScanReport) -> ScanReport:
    return replace(scan, root=".", findings=[public_finding(finding) for finding in scan.findings])


def _assessment(scan: ScanReport, public_scan: ScanReport) -> dict:
    result = assess_report(scan).to_dict()
    public_findings = {finding.finding_id: finding for finding in public_scan.findings}
    for item in result["assessments"]:
        evidence = item["evidence"]
        finding = public_findings.get(evidence["finding_id"])
        evidence["excerpt"] = finding.evidence if finding else REDACTED_SOURCE_EVIDENCE
        if finding:
            evidence["library"] = finding.library
    return result


def _cbom(public_scan: ScanReport, root: Path) -> dict:
    dependencies = [
        dependency
        if not dependency.version_constraint
        or _SAFE_CONSTRAINT.fullmatch(dependency.version_constraint)
        else replace(dependency, version_constraint=None)
        for dependency in discover_dependencies(root)
    ]
    return build_cbom(public_scan, dependencies, application_name="qyphra-upload")


def _reports(path: Path, limits: GraphLimits, max_result_bytes: int) -> JobOutcome:
    with prepare_repository(path, limits=limits.ingestion) as repository:
        inputs = collect_inputs(repository.root, limits)
        scan = inputs.scan
        scan.findings.sort(key=lambda item: (item.file, item.line, item.column, item.rule_id))
        scan.errors.sort()
        public_scan = _public_scan(scan)
        diagnostics = []
        if scan.errors:
            diagnostics.append(
                Diagnostic(
                    code="input_diagnostics",
                    message=f"{len(scan.errors)} input issues are listed in the reports.",
                )
            )
        generators: tuple[tuple[Artifact, Callable[[], object]], ...] = (
            (Artifact.FINDINGS, public_scan.to_dict),
            (Artifact.ASSESSMENT, lambda: _assessment(scan, public_scan)),
            (Artifact.CBOM, lambda: _cbom(public_scan, repository.root)),
            (Artifact.GRAPH, lambda: build_graph(inputs, limits)),
        )
        reports = {}
        remaining = max_result_bytes
        for artifact, generate in generators:
            serializer = _SERIALIZERS[artifact]
            try:
                body = serializer.dump_json(serializer.validate_python(generate()), by_alias=True)
            except GraphLimitError:
                diagnostics.append(
                    Diagnostic(
                        code="graph_limit",
                        message="The graph exceeded its construction limits.",
                        artifact=artifact,
                    )
                )
                continue
            except Exception:
                diagnostics.append(
                    Diagnostic(
                        code="component_failed",
                        message="This result could not be generated.",
                        artifact=artifact,
                    )
                )
                continue
            if len(body) > remaining:
                diagnostics.append(
                    Diagnostic(
                        code="result_limit",
                        message="This result exceeded the remaining storage budget.",
                        artifact=artifact,
                    )
                )
                continue
            reports[artifact] = body
            remaining -= len(body)
        return JobOutcome(reports, tuple(diagnostics))


def process_archive(path: Path, settings: ApiSettings) -> JobOutcome:
    limits = GraphLimits(
        ingestion=IngestionLimits(
            max_files=settings.max_files,
            max_file_size=settings.max_file_bytes,
            max_total_size=settings.max_expanded_bytes,
            max_archive_size=settings.max_upload_bytes,
            max_members=settings.max_archive_members,
            strict_member_names=True,
            max_compression_ratio=settings.max_compression_ratio,
        ),
        max_entries=settings.max_archive_members,
        max_imports=10_000,
        max_findings=4_000,
        max_nodes=max(15_000, settings.max_files * 2),
        max_edges=30_000,
    )
    try:
        return _reports(path, limits, settings.max_result_bytes)
    except RepositoryLimitError as exc:
        return failed_outcome(
            "archive_limit", f"{exc}. Remove generated files or split the repository."
        )
    except (RepositoryIngestionError, NotImplementedError):
        return failed_outcome(
            "invalid_archive",
            "Recreate the ZIP using standard compression. Exclude symlinks and encrypted entries.",
        )
    except GraphLimitError:
        return failed_outcome("repository_limit", "The repository exceeded analysis input limits.")
