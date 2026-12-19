"""Deterministic performance benchmark comparing `scan --all` against 4 standalone commands."""

from __future__ import annotations

import json
import math
import os
import platform
import random
import re
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ecdat.ingestion import IngestionLimits, RepositoryLimitError, prepare_repository

_ROOT = Path(__file__).resolve().parent
_OUTPUT = _ROOT / "results" / "performance-results.json"
_EXE = str(_ROOT.parent / ".venv" / "bin" / "qyphra")
_MIB = 1024 * 1024


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (pct / 100.0)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def _run_with_rss(cmd: list[str]) -> tuple[float, float | None, int, str]:
    """Run one CLI command and return (elapsed_s, peak_rss_mib, exit_code, stderr)."""
    use_bsd_time = sys.platform == "darwin" and Path("/usr/bin/time").is_file()
    full_cmd = ["/usr/bin/time", "-l", *cmd] if use_bsd_time else cmd
    t0 = time.perf_counter()
    proc = subprocess.run(full_cmd, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - t0
    rss_mib: float | None = None
    if use_bsd_time:
        match = re.search(r"(\d+)\s+maximum resident set size", proc.stderr)
        if match:
            rss_mib = round(int(match.group(1)) / _MIB, 2)
    return elapsed, rss_mib, proc.returncode, proc.stderr


def _build_synth_repo(root: Path, source_files: int) -> dict[str, int]:
    root.mkdir(parents=True, exist_ok=True)
    per_lang = source_files // 5
    for i in range(per_lang):
        (root / f"mod_{i}.py").write_text(
            "import hashlib\n"
            "from cryptography.hazmat.primitives.asymmetric import rsa\n"
            f"def f_{i}(d: bytes):\n"
            "    return hashlib.md5(d), hashlib.sha256(d)\n",
            encoding="utf-8",
        )
        (root / f"mod_{i}.js").write_text(
            'const crypto = require("crypto");\n'
            f"exports.f_{i} = (d) => crypto.createHash(\"sha1\").update(d);\n",
            encoding="utf-8",
        )
        (root / f"mod_{i}.ts").write_text(
            'import * as crypto from "node:crypto";\n'
            f"export function f_{i}(d: Buffer) {{ "
            'return crypto.createHash("md5").update(d); }\n',
            encoding="utf-8",
        )
        (root / f"Mod_{i}.java").write_text(
            "import javax.crypto.Cipher;\n"
            "import java.security.MessageDigest;\n"
            f"class Mod_{i} {{ void m() throws Exception {{ "
            'MessageDigest.getInstance("SHA-1"); Cipher.getInstance("AES/ECB/PKCS5Padding"); } }\n',
            encoding="utf-8",
        )
        (root / f"mod_{i}.go").write_text(
            f"package p{i}\n"
            'import ("crypto/md5"; "crypto/sha256")\n'
            f"func F_{i}() {{ _ = md5.New(); _ = sha256.New() }}\n",
            encoding="utf-8",
        )
    (root / "pyproject.toml").write_text(
        '[project]\nname = "bench"\ndependencies = ["cryptography>=51", "pyjwt>=2.10"]\n',
        encoding="utf-8",
    )
    (root / "package.json").write_text(
        '{"dependencies":{"jose":"^6.0.0","crypto-js":"^4.0.0"}}\n',
        encoding="utf-8",
    )
    total_bytes = sum(p.stat().st_size for p in root.iterdir())
    return {"source_files": per_lang * 5, "total_files": per_lang * 5 + 2, "bytes": total_bytes}


def _zip_dir(source_dir: Path, dest: Path) -> int:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(source_dir.iterdir()):
            zf.write(path, path.name)
    return dest.stat().st_size


def _build_near_limit_archive(dest: Path, *, target_mib: float, seed: int = 42) -> dict[str, int]:
    """Create a ZIP containing crypto sources + deterministic pseudo-random data files."""
    rng = random.Random(seed)
    chunk_bytes = 4 * _MIB  # strictly below CLI 5 MiB max_file_size
    blob_count = int((target_mib * _MIB) // chunk_bytes)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED) as zf:
        for i in range(100):
            zf.writestr(
                f"src/mod_{i}.py",
                "import hashlib\n"
                f"def h_{i}(b: bytes):\n"
                "    return hashlib.md5(b), hashlib.sha256(b)\n",
            )
        for idx in range(blob_count):
            # Incompressible pseudo-random payload keeps ratio ~1:1 (well under 200:1 bomb guard).
            zf.writestr(f"assets/blob_{idx}.bin", rng.randbytes(chunk_bytes))
    size_bytes = dest.stat().st_size
    return {
        "source_files": 100,
        "blob_files": blob_count,
        "blob_bytes": blob_count * chunk_bytes,
        "archive_bytes": size_bytes,
        "archive_mib": round(size_bytes / _MIB, 2),
    }


def _benchmark_target(
    label: str,
    target: Path,
    *,
    source_files: int,
    warmup: int,
    runs: int,
    meta: dict[str, Any],
) -> dict[str, Any]:
    all_cmd = [_EXE, "scan", str(target), "--all", "-q"]
    sep_cmds = [
        [_EXE, "scan", str(target), "-q"],
        [_EXE, "assess", str(target), "-q"],
        [_EXE, "graph", str(target), "-q"],
        [_EXE, "cbom", str(target), "-q"],
    ]

    for _ in range(warmup):
        _, _, rc, err = _run_with_rss(all_cmd)
        if rc != 0:
            return {"label": label, "meta": meta, "status": "failed", "error": err.strip()[:300]}

    all_times: list[float] = []
    all_rss: list[float] = []
    for _ in range(runs):
        elapsed, rss, rc, err = _run_with_rss(all_cmd)
        if rc != 0:
            return {"label": label, "meta": meta, "status": "failed", "error": err.strip()[:300]}
        all_times.append(elapsed)
        if rss is not None:
            all_rss.append(rss)

    sep_times: list[float] = []
    sep_peak_rss: list[float] = []
    for _ in range(runs):
        total_elapsed = 0.0
        max_rss = 0.0
        for cmd in sep_cmds:
            elapsed, rss, rc, err = _run_with_rss(cmd)
            if rc != 0:
                return {
                    "label": label,
                    "meta": meta,
                    "status": "failed",
                    "error": err.strip()[:300],
                }
            total_elapsed += elapsed
            if rss is not None and rss > max_rss:
                max_rss = rss
        sep_times.append(total_elapsed)
        if max_rss:
            sep_peak_rss.append(max_rss)

    med_all = statistics.median(all_times)
    med_sep = statistics.median(sep_times)
    return {
        "label": label,
        "status": "ok",
        "meta": meta,
        "warmup_runs": warmup,
        "measured_runs": runs,
        "scan_all": {
            "runs_s": [round(t, 4) for t in all_times],
            "median_s": round(med_all, 4),
            "p95_s": round(_percentile(all_times, 95), 4),
            "peak_rss_mib": round(max(all_rss), 2) if all_rss else None,
            "throughput_files_per_s": round(source_files / max(med_all, 1e-6), 1),
        },
        "separate_4": {
            "runs_s": [round(t, 4) for t in sep_times],
            "median_s": round(med_sep, 4),
            "p95_s": round(_percentile(sep_times, 95), 4),
            "peak_rss_mib": round(max(sep_peak_rss), 2) if sep_peak_rss else None,
            "throughput_files_per_s": round(source_files / max(med_sep, 1e-6), 1),
        },
        "speedup_x": round(med_sep / max(med_all, 1e-6), 2),
    }


def _hardware_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "parent_ru_maxrss_raw": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    if sys.platform == "darwin":
        for key, field in (
            ("machdep.cpu.brand_string", "cpu_brand"),
            ("hw.memsize", "memory_bytes"),
        ):
            res = subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, check=False)
            if res.returncode == 0:
                val = res.stdout.strip()
                info[field] = int(val) if field == "memory_bytes" else val
    return info


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=_OUTPUT)
    args = parser.parse_args()
    output_path: Path = args.output

    if not Path(_EXE).is_file():
        print(f"Missing CLI binary at {_EXE}", file=sys.stderr)
        return 1

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="qyphra-bench-") as tmp:
        root = Path(tmp)
        for count, warmup, runs in ((100, 1, 5), (1000, 1, 5), (5000, 1, 3)):
            repo_dir = root / f"synth_{count}"
            meta = _build_synth_repo(repo_dir, count)
            results.append(
                _benchmark_target(
                    f"synth_{count}_dir",
                    repo_dir,
                    source_files=meta["source_files"],
                    warmup=warmup,
                    runs=runs,
                    meta=meta,
                )
            )
            zip_path = root / f"synth_{count}.zip"
            zip_bytes = _zip_dir(repo_dir, zip_path)
            results.append(
                _benchmark_target(
                    f"synth_{count}_zip",
                    zip_path,
                    source_files=meta["source_files"],
                    warmup=warmup,
                    runs=runs,
                    meta={**meta, "archive_bytes": zip_bytes},
                )
            )
            shutil.rmtree(repo_dir)
            zip_path.unlink()

        near_limit = root / "near_limit_48mib.zip"
        near_meta = _build_near_limit_archive(near_limit, target_mib=48.0)
        results.append(
            _benchmark_target(
                "archive_48mib_near_limit",
                near_limit,
                source_files=near_meta["source_files"],
                warmup=1,
                runs=3,
                meta=near_meta,
            )
        )
        near_limit.unlink()

        # Verify CLI enforces the 50 MiB max_archive_size limit cleanly.
        oversized = root / "oversized_51mib.zip"
        _build_near_limit_archive(oversized, target_mib=52.0, seed=99)
        over_rejected = False
        over_error = ""
        try:
            with prepare_repository(oversized):
                pass
        except RepositoryLimitError as exc:
            over_rejected = True
            over_error = str(exc)

    limits = IngestionLimits()
    payload = {
        "benchmark_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "hardware": _hardware_info(),
        "cli_ingestion_limits": {
            "max_files": limits.max_files,
            "max_file_size_bytes": limits.max_file_size,
            "max_total_size_bytes": limits.max_total_size,
            "max_archive_size_bytes": limits.max_archive_size,
            "max_members": limits.max_members,
            "strict_member_names": limits.strict_member_names,
            "max_compression_ratio": limits.max_compression_ratio,
        },
        "oversized_archive_check": {
            "rejected": over_rejected,
            "error": over_error,
        },
        "methodology": {
            "comparison": "Unified `qyphra scan <target> --all -q` vs 4 standalone commands",
            "rss_measurement": "`/usr/bin/time -l` maximum resident set size (bytes -> MiB)",
            "p95_method": "linear interpolation between sorted samples",
            "archive_note": "Generated archives live in a temp dir and are deleted on exit",
        },
        "results": results,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
