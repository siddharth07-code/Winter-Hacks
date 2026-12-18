from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .assessment import assess_path
from .cbom import generate_cbom
from .graph import graph_path, graphml
from .scanner import scan_path


def build_parser(*, prog: str = "qyphra") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "Qyphra. Discover. Assess. Evolve. "
            "Agentic cryptographic intelligence and post-quantum migration planning platform."
        ),
        epilog="The CLI supports static repository analysis and local standards ingestion. "
        "ecdat is a compatibility alias.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser("scan", help="scan a file, directory, or ZIP repository")
    scan.add_argument("target", type=Path)
    scan.add_argument("--output", "-o", type=Path)
    scan.add_argument("--pretty", action="store_true")
    assess = subparsers.add_parser(
        "assess",
        help="assess cryptographic risk and migration options for a path or ZIP repository",
    )
    assess.add_argument("target", type=Path)
    assess.add_argument("--output", "-o", type=Path)
    assess.add_argument("--pretty", action="store_true")
    graph = subparsers.add_parser(
        "graph", help="build a static dependency graph and migration order for a path or ZIP"
    )
    graph.add_argument("target", type=Path)
    graph.add_argument("--output", "-o", type=Path, help="write graph JSON to this path")
    graph.add_argument("--pretty", action="store_true")
    graph.add_argument("--graphml", type=Path, help="also write a GraphML graph to this path")
    graph.add_argument(
        "--impact", action="append", default=[], help="analyze a node ID or relative file path"
    )
    cbom = subparsers.add_parser(
        "cbom", help="generate a CycloneDX 1.6 CBOM from a path or ZIP repository"
    )
    cbom.add_argument("target", type=Path)
    cbom.add_argument("--name", help="application name used in CBOM metadata")
    cbom.add_argument("--output", "-o", type=Path)
    cbom.add_argument("--pretty", action="store_true")
    corpus = subparsers.add_parser("corpus", help="manage the local authoritative standards corpus")
    corpus.add_argument("--directory", type=Path, default=Path(".qyphra-corpus"))
    actions = corpus.add_subparsers(dest="action", required=True)
    actions.add_parser("sources", help="list the verified publication registry")
    actions.add_parser("status", help="show the local corpus manifest")
    actions.add_parser("index", help="build a local search index from cached publications")
    search = actions.add_parser("search", help="search the local corpus index")
    search.add_argument("query")
    search.add_argument("--method", choices=("bm25", "semantic", "hybrid"), default="hybrid")
    search.add_argument("--limit", type=int, default=5)
    evaluation = actions.add_parser("evaluate", help="score retrieval against labeled citations")
    evaluation.add_argument("queries", type=Path)
    evidence = actions.add_parser("evidence", help="retrieve standards evidence for a scan report")
    evidence.add_argument("report", type=Path, help="existing scan or API findings JSON")
    evidence.add_argument("--method", choices=("bm25", "semantic", "hybrid"), default="bm25")
    evidence.add_argument("--limit", type=int, default=5, help="maximum citations per finding")
    guidance = actions.add_parser(
        "guidance", help="review applicable standards guidance for a scan"
    )
    guidance.add_argument("report", type=Path, help="existing scan or API findings JSON")
    for action, help_text in (
        ("ingest", "download missing allowlisted sources"),
        ("refresh", "recheck sources and retain changed snapshots"),
    ):
        operation = actions.add_parser(action, help=help_text)
        operation.add_argument("sources", nargs="*", metavar="SOURCE_ID")
    worker = subparsers.add_parser("worker", help="run the SQS asynchronous scan worker")
    worker.add_argument("--concurrency", type=int, default=None)
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--reconcile-dlq", action="store_true")
    return parser


def main(*, prog: str = "qyphra") -> int:
    args = build_parser(prog=prog).parse_args()
    if args.command == "worker":
        from .api_worker import main as worker_main

        return worker_main(
            [],
            concurrency=args.concurrency,
            once=args.once,
            reconcile_dlq=args.reconcile_dlq,
        )
    if args.command == "corpus":
        from .corpus import ingest, load_manifest
        from .corpus_fetch import CorpusError
        from .corpus_registry import REGISTRY_VERSION, SOURCES

        try:
            if args.action == "sources":
                result = {
                    "registry_version": REGISTRY_VERSION,
                    "sources": [asdict(source) for source in SOURCES.values()],
                }
            elif args.action == "status":
                result = load_manifest(args.directory)
            elif args.action in {"index", "search", "evaluate", "evidence", "guidance"}:
                from .retrieval import build_index, open_index

                if args.action == "index":
                    result = build_index(args.directory)
                elif args.action == "search":
                    index = open_index(args.directory)
                    result = {
                        "method": args.method,
                        "results": index.search(args.query, args.method, args.limit),
                    }
                elif args.action == "evaluate":
                    from .retrieval_eval import evaluate, load_queries

                    result = evaluate(open_index(args.directory), load_queries(args.queries))
                elif args.action == "evidence":
                    from .finding_evidence import evidence_for_findings, load_findings

                    findings = load_findings(args.report)
                    result = evidence_for_findings(
                        open_index(args.directory), findings, args.method, args.limit
                    )
                else:
                    from .finding_evidence import load_findings
                    from .finding_guidance import guidance_for_findings

                    findings = load_findings(args.report)
                    result = guidance_for_findings(open_index(args.directory), findings)
            else:
                result = ingest(args.directory, args.sources, refresh=args.action == "refresh")
        except (OSError, CorpusError) as exc:
            print(f"{prog} corpus: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, sort_keys=True))
        return int(any(item["status"] == "failed" for item in result.get("results", [])))
    if args.command == "scan":
        report = scan_path(args.target)
        result = report.to_dict()
        exit_code = 1 if report.errors else 0
    elif args.command == "assess":
        assessment = assess_path(args.target)
        result = assessment.to_dict()
        exit_code = 1 if assessment.scan_errors else 0
    elif args.command == "graph":
        try:
            if args.output and args.graphml and args.output.resolve() == args.graphml.resolve():
                raise ValueError("JSON and GraphML export paths must differ")
            if any(
                export and export.resolve() == args.target.resolve()
                for export in (args.output, args.graphml)
            ):
                raise ValueError("graph export paths must differ from the input path")
            report = graph_path(args.target, impact=args.impact)
            if args.graphml:
                args.graphml.write_text(graphml(report), encoding="utf-8")
            result = report.to_dict()
            exit_code = 1 if report.errors else 0
        except (OSError, ValueError) as exc:
            print(f"{prog} graph: {exc}", file=sys.stderr)
            return 1
    else:
        result = generate_cbom(args.target, application_name=args.name)
        exit_code = 0
    payload = json.dumps(result, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return exit_code


def legacy_main() -> int:
    return main(prog="ecdat")


if __name__ == "__main__":
    raise SystemExit(main())
