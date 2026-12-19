from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

from ._version import __version__
from .assessment import assess_path, assess_report
from .cbom import build_cbom, generate_cbom
from .dependencies import discover_dependencies
from .graph import build_graph, graph_path, graphml
from .graph_inputs import GraphLimitError, GraphLimits, collect_inputs
from .ingestion import RepositoryIngestionError, prepare_repository
from .scanner import scan_path

_DEFAULT_CORPUS_DIR = Path(".qyphra-corpus")
_ALL_BUNDLE_FILES = ("findings.json", "assessment.json", "graph.json", "cbom.json")


def _cli_version() -> str:
    try:
        return package_version("qyphra")
    except PackageNotFoundError:
        return __version__


class _Progress:
    """Minimal TTY-only stage reporter writing exclusively to stderr."""

    def __init__(self, *, quiet: bool) -> None:
        self._enabled = not quiet and sys.stderr.isatty()
        self._dirty = False

    def step(self, message: str) -> None:
        if not self._enabled:
            return
        sys.stderr.write(f"\r\033[K{message}")
        sys.stderr.flush()
        self._dirty = True

    def done(self) -> None:
        if self._enabled and self._dirty:
            sys.stderr.write("\r\033[K")
            sys.stderr.flush()
            self._dirty = False


def _add_quiet_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        default=argparse.SUPPRESS,
        help="suppress progress indicators on stderr",
    )


def _add_output_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-o", "--output", type=Path, help="write output to this file path")
    parser.add_argument("-p", "--pretty", action="store_true", help="pretty-print JSON output")
    parser.add_argument(
        "-f",
        "--format",
        choices=("json", "summary"),
        default="json",
        help="output format (default: json)",
    )


def _add_corpus_dir_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-d",
        "--directory",
        type=Path,
        default=argparse.SUPPRESS,
        help=f"local standards corpus directory (default: {_DEFAULT_CORPUS_DIR})",
    )


def _resolve_corpus_dir(args: argparse.Namespace) -> Path:
    return getattr(args, "directory", _DEFAULT_CORPUS_DIR)


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _validate_target_exists(target: Path) -> Path:
    resolved = target.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(
            f"path not found: {target}. Pass an existing directory, ZIP archive, or file."
        )
    return resolved


def _check_output_targets(
    paths: list[Path],
    *,
    source: Path,
    force: bool,
    reject_inside_source: bool,
) -> None:
    resolved_paths = [path.expanduser().resolve() for path in paths]
    if len(set(resolved_paths)) != len(resolved_paths):
        raise ValueError("output paths must be distinct")
    if source.is_dir() and reject_inside_source:
        for resolved in resolved_paths:
            if _is_within(resolved, source):
                raise ValueError(
                    f"output path '{resolved}' is inside scanned directory '{source}'; "
                    "choose a location outside the target to avoid scanning generated output"
                )
    elif any(resolved == source for resolved in resolved_paths):
        raise ValueError("output path must differ from the input path")
    if not force:
        existing = [str(path) for path in resolved_paths if path.exists()]
        if existing:
            joined = ", ".join(existing)
            raise ValueError(
                f"refusing to overwrite existing output file(s): {joined}. "
                "Pass --force or choose a different output directory."
            )


def _emit_text(text: str, output: Path | None) -> None:
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


def _format_json(payload: Any, *, pretty: bool) -> str:
    return json.dumps(payload, indent=2 if pretty else None, sort_keys=True) + "\n"


def _summarize_counts(items: dict[str, int]) -> str:
    if not items:
        return "none"
    return ", ".join(f"{key}={value}" for key, value in sorted(items.items()))


def _format_summary(
    kind: str,
    payload: dict[str, Any],
    *,
    written: list[Path] | tuple[Path, ...] = (),
    guide_mode: str = "guidance",
) -> str:
    lines: list[str] = []
    if kind == "scan":
        summary = payload.get("summary", {})
        tiers: dict[str, int] = {}
        for item in payload.get("findings", ()):
            level = item.get("risk_level", "unknown")
            tiers[level] = tiers.get(level, 0) + 1
        lines.append(f"Qyphra scan summary: {payload.get('root', '.')}")
        lines.append(
            f"  Files: {summary.get('scanned_files', 0)} scanned, "
            f"{summary.get('skipped_files', 0)} skipped"
        )
        lines.append(f"  Findings: {len(payload.get('findings', ()))} ({_summarize_counts(tiers)})")
        lines.append(f"  Errors: {len(payload.get('errors', ()))}")
    elif kind == "assess":
        summary = payload.get("summary", {})
        tiers = {}
        for item in payload.get("assessments", ()):
            tier = item.get("priority", {}).get("tier", "unknown")
            tiers[tier] = tiers.get(tier, 0) + 1
        lines.append(f"Qyphra assessment summary (Policy {payload.get('policy_version', '?')})")
        lines.append(
            f"  Files: {summary.get('scanned_files', 0)} scanned, "
            f"{summary.get('skipped_files', 0)} skipped"
        )
        lines.append(
            f"  Assessments: {len(payload.get('assessments', ()))} ({_summarize_counts(tiers)})"
        )
        top = payload.get("assessments", ())[:5]
        if top:
            lines.append("  Top priorities:")
            for item in top:
                ev = item.get("evidence", {})
                pr = item.get("priority", {})
                lines.append(
                    f"    [{pr.get('score', 0):>3} {pr.get('tier', '')}] "
                    f"{ev.get('file', '')}:{ev.get('line', 0)} "
                    f"{ev.get('algorithm', '')} ({item.get('role', '')})"
                )
        lines.append(f"  Errors: {len(payload.get('scan_errors', ()))}")
    elif kind == "graph":
        stats = payload.get("summary", {})
        lines.append("Qyphra dependency graph summary")
        lines.append(f"  Nodes: {stats.get('nodes', 0)} | Edges: {stats.get('edges', 0)}")
        lines.append(
            f"  Imports: {stats.get('confirmed_imports', 0)} confirmed, "
            f"{stats.get('inferred_imports', 0)} inferred, "
            f"{stats.get('unresolved_imports', 0)} unresolved"
        )
        lines.append(
            f"  Findings: {stats.get('findings', 0)} | "
            f"Cycles: {stats.get('cyclic_components', 0)} | "
            f"Errors: {stats.get('errors', 0)}"
        )
        if payload.get("impacts"):
            lines.append(f"  Impact subjects: {len(payload['impacts'])}")
    elif kind == "cbom":
        props = {
            item["name"]: item["value"]
            for item in payload.get("metadata", {}).get("properties", ())
        }
        comps = payload.get("components", ())
        crypto = sum(1 for item in comps if item.get("type") == "cryptographic-asset")
        libs = sum(1 for item in comps if item.get("type") == "library")
        app = payload.get("metadata", {}).get("component", {}).get("name", "")
        lines.append(f"Qyphra CBOM summary (CycloneDX {payload.get('specVersion', '?')})")
        lines.append(f"  Application: {app}")
        lines.append(f"  Components: {crypto} cryptographic assets, {libs} libraries")
        lines.append(
            f"  Scanned files: {props.get('ecdat:scanned-files', '?')} | "
            f"Findings: {props.get('ecdat:findings', '?')}"
        )
    elif kind == "guide":
        items = payload.get("findings", ())
        count = len(items)
        lines.append(f"Qyphra standards {guide_mode} summary")
        lines.append(f"  Items: {count}")
        for item in items[:5]:
            loc = f"{item.get('file', '')}:{item.get('line', 0)}"
            algo = item.get("algorithm", "")
            status = item.get("status", "")
            suffix = f" ({status})" if status else ""
            lines.append(f"    {loc} {algo}{suffix}")
    elif kind == "all":
        findings = payload["findings"]
        findings_summary = findings.get("summary", {})
        assessment = payload["assessment"]
        graph = payload["graph"]
        cbom = payload["cbom"]
        g_status = payload["guidance_status"]
        tiers = {}
        for item in assessment.get("assessments", ()):
            tier = item.get("priority", {}).get("tier", "unknown")
            tiers[tier] = tiers.get(tier, 0) + 1
        stats = graph.get("summary", {})
        lines.append(f"Qyphra full analysis summary: {findings.get('root', '.')}")
        lines.append(
            f"  Files: {findings_summary.get('scanned_files', 0)} scanned, "
            f"{findings_summary.get('skipped_files', 0)} skipped"
        )
        lines.append(f"  Findings: {len(findings.get('findings', ()))}")
        lines.append(
            f"  Assessments: {len(assessment.get('assessments', ()))} ({_summarize_counts(tiers)})"
        )
        lines.append(
            f"  Graph: {stats.get('nodes', 0)} nodes, {stats.get('edges', 0)} edges, "
            f"{stats.get('cyclic_components', 0)} cyclic components"
        )
        lines.append(f"  CBOM components: {len(cbom.get('components', ()))}")
        if g_status["available"]:
            g_count = len((payload.get("guidance") or {}).get("findings", ()))
            lines.append(f"  Guidance: available ({g_count} items)")
        else:
            lines.append(f"  Guidance: unavailable ({g_status['reason']})")
        lines.append(f"  Errors: {len(findings.get('errors', ()))}")
        if written:
            lines.append("  Wrote:")
            for path in written:
                lines.append(f"    {path}")
    return "\n".join(lines) + "\n"


def build_parser(*, prog: str = "qyphra") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "Qyphra. Discover. Assess. Evolve. "
            "Agentic cryptographic intelligence and post-quantum migration planning platform."
        ),
        epilog=(
            "The CLI supports static repository analysis and local standards ingestion. "
            "ecdat is a compatibility alias."
        ),
    )
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {_cli_version()}")
    _add_quiet_flag(parser)
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan = subparsers.add_parser("scan", help="scan a file, directory, or ZIP repository")
    scan.add_argument("target", nargs="?", type=Path, default=Path("."))
    scan.add_argument(
        "--all",
        action="store_true",
        help="generate findings, assessment, graph, CBOM, and optional guidance in one pass",
    )
    scan.add_argument(
        "--out-dir",
        type=Path,
        help="write individual artifacts into this directory (requires --all)",
    )
    scan.add_argument(
        "--force",
        action="store_true",
        help="allow overwriting existing artifact files when using --out-dir",
    )
    scan.add_argument("-n", "--name", help="application name used in CBOM metadata (with --all)")
    scan.add_argument(
        "-i",
        "--impact",
        action="append",
        default=[],
        help="analyze a node ID or relative file path (with --all)",
    )
    scan.add_argument(
        "-g", "--graphml", type=Path, help="also write a GraphML graph to this path (with --all)"
    )
    _add_corpus_dir_flag(scan)
    _add_output_flags(scan)
    _add_quiet_flag(scan)

    assess = subparsers.add_parser(
        "assess",
        help="assess cryptographic risk and migration options for a path or ZIP repository",
    )
    assess.add_argument("target", nargs="?", type=Path, default=Path("."))
    _add_output_flags(assess)
    _add_quiet_flag(assess)

    graph = subparsers.add_parser(
        "graph", help="build a static dependency graph and migration order for a path or ZIP"
    )
    graph.add_argument("target", nargs="?", type=Path, default=Path("."))
    graph.add_argument("-g", "--graphml", type=Path, help="also write a GraphML graph to this path")
    graph.add_argument(
        "-i",
        "--impact",
        action="append",
        default=[],
        help="analyze a node ID or relative file path",
    )
    _add_output_flags(graph)
    _add_quiet_flag(graph)

    cbom = subparsers.add_parser(
        "cbom", help="generate a CycloneDX 1.6 CBOM from a path or ZIP repository"
    )
    cbom.add_argument("target", nargs="?", type=Path, default=Path("."))
    cbom.add_argument("-n", "--name", help="application name used in CBOM metadata")
    _add_output_flags(cbom)
    _add_quiet_flag(cbom)

    guide = subparsers.add_parser(
        "guide",
        help="review standards-backed guidance for a repository, ZIP, or scan report",
    )
    guide.add_argument("target", nargs="?", type=Path, default=Path("."))
    guide.add_argument(
        "-e",
        "--evidence",
        action="store_true",
        help="return retrieved citation evidence instead of synthesized guidance",
    )
    guide.add_argument(
        "-m",
        "--method",
        choices=("bm25", "semantic", "hybrid"),
        default="hybrid",
        help="retrieval method used with --evidence (default: hybrid)",
    )
    guide.add_argument(
        "-l",
        "--limit",
        type=int,
        default=5,
        help="maximum citations per finding with --evidence (default: 5)",
    )
    _add_corpus_dir_flag(guide)
    _add_output_flags(guide)
    _add_quiet_flag(guide)

    corpus = subparsers.add_parser("corpus", help="manage the local authoritative standards corpus")
    _add_corpus_dir_flag(corpus)
    _add_quiet_flag(corpus)
    actions = corpus.add_subparsers(dest="action", required=True)

    for name, help_text in (
        ("sources", "list the verified publication registry"),
        ("status", "show the local corpus manifest"),
        ("index", "build a local search index from cached publications"),
    ):
        action_parser = actions.add_parser(name, help=help_text)
        _add_corpus_dir_flag(action_parser)
        action_parser.add_argument("-o", "--output", type=Path, help="write JSON to this path")
        _add_quiet_flag(action_parser)

    search = actions.add_parser("search", help="search the local corpus index")
    search.add_argument("query")
    search.add_argument(
        "-m", "--method", choices=("bm25", "semantic", "hybrid"), default="hybrid"
    )
    search.add_argument("-l", "--limit", type=int, default=5)
    _add_corpus_dir_flag(search)
    search.add_argument("-o", "--output", type=Path, help="write JSON to this path")
    _add_quiet_flag(search)

    for name in ("evaluate", "eval"):
        evaluation = actions.add_parser(name, help="score retrieval against labeled citations")
        evaluation.add_argument("queries", type=Path)
        _add_corpus_dir_flag(evaluation)
        evaluation.add_argument("-o", "--output", type=Path, help="write JSON to this path")
        _add_quiet_flag(evaluation)

    evidence = actions.add_parser("evidence", help="retrieve standards evidence for a scan report")
    evidence.add_argument("report", type=Path, help="existing scan or API findings JSON")
    evidence.add_argument(
        "-m", "--method", choices=("bm25", "semantic", "hybrid"), default="bm25"
    )
    evidence.add_argument(
        "-l", "--limit", type=int, default=5, help="maximum citations per finding"
    )
    _add_corpus_dir_flag(evidence)
    evidence.add_argument("-o", "--output", type=Path, help="write JSON to this path")
    _add_quiet_flag(evidence)

    guidance = actions.add_parser(
        "guidance", help="review applicable standards guidance for a scan"
    )
    guidance.add_argument("report", type=Path, help="existing scan or API findings JSON")
    _add_corpus_dir_flag(guidance)
    guidance.add_argument("-o", "--output", type=Path, help="write JSON to this path")
    _add_quiet_flag(guidance)

    for action, help_text in (
        ("ingest", "download missing allowlisted sources"),
        ("refresh", "recheck sources and retain changed snapshots"),
    ):
        operation = actions.add_parser(action, help=help_text)
        operation.add_argument("sources", nargs="*", metavar="SOURCE_ID")
        _add_corpus_dir_flag(operation)
        operation.add_argument("-o", "--output", type=Path, help="write JSON to this path")
        _add_quiet_flag(operation)

    sync = actions.add_parser("sync", help="download missing sources (or refresh with --refresh)")
    sync.add_argument("sources", nargs="*", metavar="SOURCE_ID")
    sync.add_argument(
        "-r", "--refresh", action="store_true", help="recheck existing cached snapshots"
    )
    _add_corpus_dir_flag(sync)
    sync.add_argument("-o", "--output", type=Path, help="write JSON to this path")
    _add_quiet_flag(sync)

    worker = subparsers.add_parser("worker", help="run the SQS asynchronous scan worker")
    worker.add_argument("-c", "--concurrency", type=int, default=None)
    worker_mode = worker.add_mutually_exclusive_group()
    worker_mode.add_argument("--once", action="store_true")
    worker_mode.add_argument("--reconcile-dlq", action="store_true")
    _add_quiet_flag(worker)
    return parser


def _handle_corpus(args: argparse.Namespace) -> int:
    from .corpus import ingest, load_manifest
    from .corpus_registry import REGISTRY_VERSION, SOURCES

    directory = _resolve_corpus_dir(args)
    if args.action == "sources":
        result: dict[str, Any] = {
            "registry_version": REGISTRY_VERSION,
            "sources": [asdict(source) for source in SOURCES.values()],
        }
    elif args.action == "status":
        result = load_manifest(directory)
    elif args.action in {"index", "search", "evaluate", "eval", "evidence", "guidance"}:
        from .retrieval import build_index, open_index

        if args.action == "index":
            result = build_index(directory)
        elif args.action == "search":
            index = open_index(directory)
            result = {
                "method": args.method,
                "results": index.search(args.query, args.method, args.limit),
            }
        elif args.action in {"evaluate", "eval"}:
            from .retrieval_eval import evaluate, load_queries

            result = evaluate(open_index(directory), load_queries(args.queries))
        elif args.action == "evidence":
            from .finding_evidence import evidence_for_findings, load_findings

            findings = load_findings(args.report)
            result = evidence_for_findings(open_index(directory), findings, args.method, args.limit)
        else:
            from .finding_evidence import load_findings
            from .finding_guidance import guidance_for_findings

            findings = load_findings(args.report)
            result = guidance_for_findings(open_index(directory), findings)
    else:
        refresh = args.action == "refresh" or (args.action == "sync" and args.refresh)
        result = ingest(directory, args.sources, refresh=refresh)

    _emit_text(_format_json(result, pretty=True), getattr(args, "output", None))
    return int(any(item["status"] == "failed" for item in result.get("results", [])))


def _handle_guide(args: argparse.Namespace, progress: _Progress) -> int:
    from .finding_evidence import evidence_for_findings, load_findings
    from .finding_guidance import guidance_for_findings
    from .retrieval import open_index

    source = _validate_target_exists(args.target)
    corpus_dir = _resolve_corpus_dir(args)

    if source.is_file() and source.suffix.lower() == ".json":
        progress.step("Loading findings report...")
        findings = load_findings(source)
        exit_code = 0
    else:
        progress.step("Scanning repository for standards review...")
        report = scan_path(source, include_certificate_key_sizes=True)
        findings = report.findings
        exit_code = 1 if report.errors else 0

    progress.step("Searching local standards corpus...")
    index = open_index(corpus_dir)
    if args.evidence:
        result = evidence_for_findings(index, findings, args.method, args.limit)
    else:
        result = guidance_for_findings(index, findings)

    progress.done()
    guide_mode = "evidence" if args.evidence else "guidance"
    text = (
        _format_summary("guide", result, guide_mode=guide_mode)
        if args.format == "summary"
        else _format_json(result, pretty=args.pretty)
    )
    _emit_text(text, args.output)
    return exit_code


def _write_scan_all(
    args: argparse.Namespace, parser: argparse.ArgumentParser, prog: str, progress: _Progress
) -> int:
    source = _validate_target_exists(args.target)
    if args.out_dir and args.output:
        parser.error("use either --out-dir or --output, not both")
    if args.output and args.graphml and args.output.resolve() == args.graphml.resolve():
        parser.error("JSON and GraphML export paths must differ")

    if args.out_dir:
        out_dir = args.out_dir.expanduser().resolve()
        if out_dir.exists() and not out_dir.is_dir():
            raise ValueError(f"--out-dir '{args.out_dir}' exists and is not a directory")
        if source.is_dir() and _is_within(out_dir, source):
            raise ValueError(
                f"output directory '{args.out_dir}' is inside scanned directory '{args.target}'; "
                "choose a location outside the target to avoid scanning generated output"
            )
        base_targets = [out_dir / name for name in _ALL_BUNDLE_FILES]
        if args.graphml:
            base_targets.append(args.graphml)
        _check_output_targets(
            base_targets, source=source, force=args.force, reject_inside_source=True
        )
    elif args.graphml:
        _check_output_targets(
            [args.graphml], source=source, force=args.force, reject_inside_source=True
        )

    limits = GraphLimits()
    subjects = []
    for selector in args.impact:
        subjects.append(selector)
        if len(subjects) > limits.max_impact_subjects:
            raise GraphLimitError("graph impact subject limit exceeded")

    progress.step("Preparing repository...")
    with prepare_repository(source, limits=limits.ingestion) as repository:
        progress.step("Scanning sources, certificates, and imports...")
        inputs = collect_inputs(repository.root, limits)
        inputs.scan.findings.sort(
            key=lambda item: (item.file, item.line, item.column, item.rule_id)
        )
        inputs.scan.errors.sort()
        dependencies = discover_dependencies(repository.root)
        app_name = args.name or (source.stem if repository.from_archive else source.name)

    scan_report = inputs.scan
    scan_report.root = str(source)

    progress.step("Running Policy 1.0 risk assessment...")
    assessment_report = assess_report(scan_report)

    progress.step("Building dependency graph...")
    graph_report = build_graph(inputs, limits, tuple(sorted(set(subjects))))

    progress.step("Generating CycloneDX 1.6 CBOM...")
    cbom_payload = build_cbom(scan_report, dependencies, application_name=app_name)

    progress.step("Checking local standards corpus...")
    corpus_dir = _resolve_corpus_dir(args)
    guidance_payload: dict[str, Any] | None = None
    guidance_warning: str | None = None
    manifest_file = corpus_dir / "manifest.json"
    index_file = corpus_dir / "retrieval-v1.npz"
    if not manifest_file.is_file():
        reason = "no local corpus manifest; run corpus sync"
        guidance_status: dict[str, Any] = {
            "available": False,
            "directory": str(corpus_dir),
            "reason": reason,
        }
        guidance_warning = f"standards guidance unavailable ({reason})"
    elif not index_file.is_file():
        reason = "no retrieval index; run corpus index"
        guidance_status = {
            "available": False,
            "directory": str(corpus_dir),
            "reason": reason,
        }
        guidance_warning = f"standards guidance unavailable ({reason})"
    else:
        from .corpus_fetch import CorpusError
        from .finding_guidance import guidance_for_findings
        from .retrieval import open_index

        try:
            index = open_index(corpus_dir)
            guidance_payload = guidance_for_findings(index, scan_report.findings)
            guidance_status = {"available": True, "directory": str(corpus_dir)}
        except (OSError, CorpusError) as exc:
            guidance_status = {
                "available": False,
                "directory": str(corpus_dir),
                "reason": str(exc),
            }
            guidance_warning = f"standards guidance unavailable ({exc})"

    bundle = {
        "schema_version": "1.0",
        "findings": scan_report.to_dict(),
        "assessment": assessment_report.to_dict(),
        "graph": graph_report.to_dict(),
        "cbom": cbom_payload,
        "guidance": guidance_payload,
        "guidance_status": guidance_status,
    }
    progress.done()

    written: list[Path] = []
    if args.out_dir:
        out_dir = args.out_dir.expanduser().resolve()
        planned = list(_ALL_BUNDLE_FILES)
        if guidance_payload is not None:
            planned.append("guidance.json")
        file_targets = [out_dir / name for name in planned]
        if args.graphml:
            file_targets.append(args.graphml)
        _check_output_targets(
            file_targets, source=source, force=args.force, reject_inside_source=True
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in planned:
            dest = out_dir / name
            dest.write_text(
                _format_json(bundle[name.removesuffix(".json")], pretty=args.pretty),
                encoding="utf-8",
            )
            written.append(dest)
        if args.graphml:
            args.graphml.parent.mkdir(parents=True, exist_ok=True)
            args.graphml.write_text(graphml(graph_report), encoding="utf-8")
            written.append(args.graphml.expanduser().resolve())
        if args.format == "summary":
            print(_format_summary("all", bundle, written=written), end="")
        else:
            manifest = {
                "schema_version": "1.0",
                "output_dir": str(out_dir),
                "files": [str(path) for path in written],
                "guidance_status": guidance_status,
            }
            print(_format_json(manifest, pretty=args.pretty), end="")
    else:
        if args.graphml:
            args.graphml.parent.mkdir(parents=True, exist_ok=True)
            args.graphml.write_text(graphml(graph_report), encoding="utf-8")
            written.append(args.graphml.expanduser().resolve())
        text = (
            _format_summary("all", bundle, written=written)
            if args.format == "summary"
            else _format_json(bundle, pretty=args.pretty)
        )
        _emit_text(text, args.output)

    if guidance_warning and not getattr(args, "quiet", False):
        print(f"{prog} scan: {guidance_warning}", file=sys.stderr)
    return 1 if scan_report.errors else 0


def main(*, prog: str = "qyphra") -> int:
    parser = build_parser(prog=prog)
    args = parser.parse_args()
    quiet = getattr(args, "quiet", False)
    progress = _Progress(quiet=quiet)

    if args.command == "worker":
        from .api_worker import main as worker_main

        return worker_main(
            [],
            prog=f"{prog} worker",
            concurrency=args.concurrency,
            once=args.once,
            reconcile_dlq=args.reconcile_dlq,
        )

    from .corpus_fetch import CorpusError

    try:
        if args.command == "corpus":
            return _handle_corpus(args)
        if args.command == "guide":
            return _handle_guide(args, progress)
        if args.command == "scan":
            if args.all:
                return _write_scan_all(args, parser, prog, progress)
            if args.out_dir is not None:
                parser.error("--out-dir requires --all")
            if args.force:
                parser.error("--force requires --all --out-dir")
            if (
                args.name is not None
                or args.impact
                or args.graphml is not None
                or hasattr(args, "directory")
            ):
                parser.error("--name, --impact, --graphml, and --directory require --all")
            source = _validate_target_exists(args.target)
            progress.step("Scanning repository...")
            report = scan_path(source)
            progress.done()
            result = report.to_dict()
            exit_code = 1 if report.errors else 0
            kind = "scan"
        elif args.command == "assess":
            source = _validate_target_exists(args.target)
            progress.step("Assessing cryptographic risk...")
            assessment = assess_path(source)
            progress.done()
            result = assessment.to_dict()
            exit_code = 1 if assessment.scan_errors else 0
            kind = "assess"
        elif args.command == "graph":
            source = _validate_target_exists(args.target)
            if args.output and args.graphml and args.output.resolve() == args.graphml.resolve():
                raise ValueError("JSON and GraphML export paths must differ")
            if any(
                export and export.resolve() == source
                for export in (args.output, args.graphml)
            ):
                raise ValueError("graph export paths must differ from the input path")
            progress.step("Building dependency graph...")
            report = graph_path(source, impact=args.impact)
            if args.graphml:
                args.graphml.parent.mkdir(parents=True, exist_ok=True)
                args.graphml.write_text(graphml(report), encoding="utf-8")
            progress.done()
            result = report.to_dict()
            exit_code = 1 if report.errors else 0
            kind = "graph"
        else:
            source = _validate_target_exists(args.target)
            progress.step("Generating CycloneDX 1.6 CBOM...")
            result = generate_cbom(source, application_name=args.name)
            progress.done()
            exit_code = 0
            kind = "cbom"

        text = (
            _format_summary(kind, result)
            if args.format == "summary"
            else _format_json(result, pretty=args.pretty)
        )
        _emit_text(text, args.output)
        return exit_code
    except (OSError, ValueError, CorpusError, RepositoryIngestionError, UnicodeError) as exc:
        progress.done()
        print(f"{prog} {args.command}: {exc}", file=sys.stderr)
        return 1


def legacy_main() -> int:
    return main(prog="ecdat")


if __name__ == "__main__":
    raise SystemExit(main())
