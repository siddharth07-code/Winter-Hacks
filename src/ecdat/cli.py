from __future__ import annotations

import argparse
import json
from pathlib import Path

from .scanner import scan_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ecdat", description="Discover cryptography in source code"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser("scan", help="scan a file or directory")
    scan.add_argument("target", type=Path)
    scan.add_argument("--output", "-o", type=Path)
    scan.add_argument("--pretty", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    report = scan_path(args.target)
    payload = json.dumps(report.to_dict(), indent=2 if args.pretty else None, sort_keys=True)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
