"""Run Qyphra's detection benchmark against the independent labelled corpus."""

from __future__ import annotations

import json
import platform
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ecdat.scanner import scan_path

_ROOT = Path(__file__).resolve().parent
_CORPUS = _ROOT / "detection" / "corpus"
_LABELS = _ROOT / "detection" / "labels.json"
_OUTPUT = _ROOT / "results" / "detection-results.json"


def _metrics(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def _file_category(filename: str, algorithm: str) -> str:
    if algorithm == "TLS":
        return "tls"
    if algorithm == "X.509":
        return "x509"
    suffix = Path(filename).suffix.lower()
    return {
        ".py": "python",
        ".js": "javascript",
        ".ts": "typescript",
        ".java": "java",
        ".go": "go",
    }.get(suffix, "other")


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=_OUTPUT)
    args = parser.parse_args()
    output_path: Path = args.output

    labels = json.loads(_LABELS.read_text(encoding="utf-8"))
    report = scan_path(_CORPUS, include_certificate_key_sizes=True)

    expected_counts: Counter[tuple[str, int, str]] = Counter()
    expected_meta: dict[tuple[str, int, str], list[dict[str, Any]]] = defaultdict(list)
    for entry in labels["expected_positives"]:
        key = (entry["file"], entry["line"], entry["algorithm"])
        expected_counts[key] += 1
        expected_meta[key].append(entry)

    detected_counts: Counter[tuple[str, int, str]] = Counter()
    detected_items: dict[tuple[str, int, str], list[dict[str, Any]]] = defaultdict(list)
    for finding in report.findings:
        key = (finding.file, finding.line, finding.algorithm)
        detected_counts[key] += 1
        detected_items[key].append(
            {
                "file": finding.file,
                "line": finding.line,
                "algorithm": finding.algorithm,
                "language": finding.language,
                "operation": finding.operation,
                "rule_id": finding.rule_id,
            }
        )

    negative_lines = {(item["file"], item["line"]) for item in labels["expected_negatives"]}
    ambiguous_lines = {(item["file"], item["line"]) for item in labels["dynamic_ambiguous"]}
    unsupported_lines = {
        (item["file"], item["line"]) for item in labels["out_of_scope_unsupported"]
    }

    all_keys = sorted(set(expected_counts) | set(detected_counts))
    cat_tp: Counter[str] = Counter()
    cat_fp: Counter[str] = Counter()
    cat_fn: Counter[str] = Counter()
    false_positives: list[dict[str, Any]] = []
    false_negatives: list[dict[str, Any]] = []
    lookalike_fps: list[dict[str, Any]] = []
    ambiguous_hits: list[dict[str, Any]] = []
    unsupported_hits: list[dict[str, Any]] = []

    for key in all_keys:
        file_name, line, algo = key
        cat = (
            expected_meta[key][0]["category"]
            if key in expected_meta
            else _file_category(file_name, algo)
        )
        exp = expected_counts[key]
        det = detected_counts[key]
        matched = min(exp, det)
        cat_tp[cat] += matched
        if det > exp:
            extra = det - exp
            if (file_name, line) in ambiguous_lines:
                ambiguous_hits.append(
                    {"file": file_name, "line": line, "algorithm": algo, "count": extra}
                )
            elif (file_name, line) in unsupported_lines:
                unsupported_hits.append(
                    {"file": file_name, "line": line, "algorithm": algo, "count": extra}
                )
            else:
                cat_fp[cat] += extra
                detail = {
                    "file": file_name,
                    "line": line,
                    "algorithm": algo,
                    "category": cat,
                    "extra_count": extra,
                    "lookalike": (file_name, line) in negative_lines,
                }
                false_positives.append(detail)
                if detail["lookalike"]:
                    lookalike_fps.append(detail)
        if exp > det:
            missing = exp - det
            cat_fn[cat] += missing
            false_negatives.append(
                {
                    "file": file_name,
                    "line": line,
                    "algorithm": algo,
                    "category": cat,
                    "missing_count": missing,
                    "kind": expected_meta[key][0].get("kind", "supported"),
                }
            )

    categories = sorted(set(cat_tp) | set(cat_fp) | set(cat_fn))
    per_category = {cat: _metrics(cat_tp[cat], cat_fp[cat], cat_fn[cat]) for cat in categories}
    overall = _metrics(sum(cat_tp.values()), sum(cat_fp.values()), sum(cat_fn.values()))

    payload = {
        "benchmark_version": labels["benchmark_version"],
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "corpus": {
            "directory": str(_CORPUS.relative_to(_ROOT.parent)),
            "scanned_files": report.scanned_files,
            "skipped_files": report.skipped_files,
            "scan_errors": report.errors,
            "expected_positives": sum(expected_counts.values()),
            "expected_negatives": len(labels["expected_negatives"]),
            "dynamic_ambiguous": len(labels["dynamic_ambiguous"]),
            "out_of_scope_unsupported": len(labels["out_of_scope_unsupported"]),
            "total_scanner_findings": len(report.findings),
        },
        "overall": overall,
        "per_category": per_category,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "lookalike_false_positives": lookalike_fps,
        "ambiguous_detected": ambiguous_hits,
        "unsupported_detected": unsupported_hits,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
