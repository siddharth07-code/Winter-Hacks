from __future__ import annotations

import argparse
import json
from pathlib import Path

from .cbom import generate_cbom
from .scanner import scan_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ecdat", description="Discover cryptography in source code"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser("scan", help="scan a file, directory, or ZIP repository")
    scan.add_argument("target", type=Path)
    scan.add_argument("--output", "-o", type=Path)
    scan.add_argument("--pretty", action="store_true")
    cbom = subparsers.add_parser(
        "cbom", help="generate a CycloneDX 1.6 CBOM from a path or ZIP repository"
    )
    cbom.add_argument("target", type=Path)
    cbom.add_argument("--name", help="application name used in CBOM metadata")
    cbom.add_argument("--output", "-o", type=Path)
    cbom.add_argument("--pretty", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "scan":
        report = scan_path(args.target)
        result = report.to_dict()
        exit_code = 1 if report.errors else 0
    else:
        result = generate_cbom(args.target, application_name=args.name)
        exit_code = 0
    payload = json.dumps(result, indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
