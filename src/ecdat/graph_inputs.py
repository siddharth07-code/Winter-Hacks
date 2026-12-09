from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .certificates import CERTIFICATE_SUFFIXES
from .graph_imports import ImportIntent, parse_imports
from .ingestion import IngestionLimits, is_ignored_path
from .models import ScanReport
from .scanner import SUPPORTED_SUFFIXES, scan_certificates, scan_source

_CONFIG_FILES = {"go.mod", "tsconfig.json", "pyproject.toml", "requirements.txt"}
_LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".go": "go",
    ".java": "java",
    ".ts": "typescript",
    ".tsx": "typescript",
}


class GraphLimitError(ValueError):
    """Raised when repository graph construction exceeds its configured bounds."""


@dataclass(frozen=True, slots=True)
class GraphLimits:
    ingestion: IngestionLimits = IngestionLimits()
    max_entries: int = 50_000
    max_imports: int = 30_000
    max_findings: int = 12_000
    max_nodes: int = 50_000
    max_edges: int = 90_000
    max_impact_subjects: int = 20


@dataclass(frozen=True, slots=True)
class SourceUnit:
    path: str
    language: str
    declarations: tuple[str, ...]
    imports: tuple[ImportIntent, ...]


@dataclass(frozen=True, slots=True)
class GraphInputs:
    sources: tuple[SourceUnit, ...]
    certificates: tuple[str, ...]
    configs: dict[str, str]
    scan: ScanReport


def _candidates(root: Path, limits: GraphLimits) -> Iterator[Path]:
    if root.is_file():
        if not is_ignored_path(Path(root.name)):
            yield root
        return
    pending = [root]
    count = 0
    while pending:
        directory = pending.pop()
        children = []
        with os.scandir(directory) as entries:
            for entry in entries:
                count += 1
                if count > limits.max_entries:
                    raise GraphLimitError("graph repository entry limit exceeded")
                if not is_ignored_path(Path(entry.name)) and not entry.is_symlink():
                    children.append(entry)
        for entry in sorted(children, key=lambda child: child.name):
            if entry.is_dir(follow_symlinks=False):
                pending.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                yield Path(entry.path)


def _read(path: Path, limit: int) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as source:
        status = os.fstat(source.fileno())
        if not stat.S_ISREG(status.st_mode):
            raise OSError("graph inputs must be regular files")
        if status.st_size > limit:
            raise GraphLimitError("graph input size limit exceeded")
        data = source.read(limit + 1)
        if len(data) > limit:
            raise GraphLimitError("graph input size limit exceeded")
        return data


def collect_inputs(root: Path, limits: GraphLimits) -> GraphInputs:
    base = root.parent if root.is_file() else root
    sources: list[SourceUnit] = []
    certificates: list[str] = []
    configs: dict[str, str] = {}
    scan = ScanReport.empty(base)
    files = size = imports = declarations_seen = 0
    for path in _candidates(root, limits):
        suffix = path.suffix.lower()
        relative = path.relative_to(base).as_posix()
        is_config = path.name in _CONFIG_FILES
        is_certificate = suffix in CERTIFICATE_SUFFIXES
        if not (is_config or is_certificate or suffix in SUPPORTED_SUFFIXES):
            continue
        language = _LANGUAGE_BY_SUFFIX.get(suffix, "javascript")
        files += 1
        if files > limits.ingestion.max_files:
            raise GraphLimitError("graph input file count limit exceeded")
        try:
            data = _read(
                path, min(limits.ingestion.max_file_size, limits.ingestion.max_total_size - size)
            )
            size += len(data)
            if is_certificate:
                certificates.append(relative)
                findings, errors = scan_certificates(data, relative, suffix, include_key_sizes=True)
                scan.findings.extend(findings)
                scan.errors.extend(f"{relative}: {error}" for error in errors)
                if errors and not findings:
                    scan.skipped_files += 1
                else:
                    scan.scanned_files += 1
            else:
                source = data.decode().replace("\r\n", "\n").replace("\r", "\n")
                if is_config:
                    configs[relative] = source
                    continue
                declarations, dependencies, parse_errors = parse_imports(source, suffix)
                declarations_seen += len(declarations)
                if declarations_seen > limits.max_nodes:
                    raise GraphLimitError("graph node limit exceeded by module declarations")
                intents = []
                for dependency in dependencies:
                    imports += 1
                    if imports > limits.max_imports:
                        raise GraphLimitError("graph import observation limit exceeded")
                    intents.append(dependency)
                findings = scan_source(source, relative, suffix)
                sources.append(SourceUnit(relative, language, declarations, tuple(intents)))
                scan.findings.extend(findings)
                scan.scanned_files += 1
                if parse_errors:
                    scan.errors.append(f"{relative}: syntax errors may limit graph coverage")
            if len(scan.findings) > limits.max_findings:
                raise GraphLimitError("graph finding limit exceeded")
        except (OSError, SyntaxError, RecursionError, UnicodeError) as exc:
            if not is_config and not is_certificate:
                sources.append(SourceUnit(relative, language, (), ()))
            scan.errors.append(
                f"{relative}: {type(exc).__name__} while reading or parsing graph input"
            )
            scan.skipped_files += 1
    return GraphInputs(
        tuple(sorted(sources, key=lambda unit: unit.path)),
        tuple(sorted(certificates)),
        configs,
        scan,
    )
