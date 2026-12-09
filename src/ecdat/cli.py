from __future__ import annotations

import argparse
import json
import sys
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
        epilog="The current CLI runs static repository analysis. ecdat is a compatibility alias.",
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
    return parser


def main(*, prog: str = "qyphra") -> int:
    args = build_parser(prog=prog).parse_args()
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
