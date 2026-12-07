from __future__ import annotations

import stat
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

IGNORED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "coverage",
    "vendor",
}


class RepositoryIngestionError(ValueError):
    """Raised when a repository archive is unsafe or exceeds configured limits."""


@dataclass(frozen=True, slots=True)
class IngestionLimits:
    max_files: int = 10_000
    max_file_size: int = 5 * 1024 * 1024
    max_total_size: int = 100 * 1024 * 1024
    max_archive_size: int = 50 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class PreparedRepository:
    root: Path
    source: Path
    from_archive: bool


def is_ignored_path(path: PurePosixPath | Path) -> bool:
    return any(part in IGNORED_DIRECTORIES for part in path.parts)


def _safe_member_path(name: str) -> PurePosixPath:
    if not name or "\\" in name:
        raise RepositoryIngestionError(f"Unsafe ZIP member path: {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise RepositoryIngestionError(f"Unsafe ZIP member path: {name!r}")
    return path


def _is_symlink(member: zipfile.ZipInfo) -> bool:
    mode = member.external_attr >> 16
    return stat.S_ISLNK(mode)


def _validated_members(
    archive: zipfile.ZipFile, limits: IngestionLimits
) -> Iterator[tuple[zipfile.ZipInfo, PurePosixPath]]:
    file_count = 0
    total_size = 0
    for member in archive.infolist():
        path = _safe_member_path(member.filename)
        if member.is_dir() or is_ignored_path(path):
            continue
        if member.flag_bits & 0x1:
            raise RepositoryIngestionError("Encrypted ZIP archives are not supported")
        if _is_symlink(member):
            raise RepositoryIngestionError(f"ZIP symlinks are not allowed: {member.filename}")

        file_count += 1
        total_size += member.file_size
        if file_count > limits.max_files:
            raise RepositoryIngestionError(f"Archive contains more than {limits.max_files} files")
        if member.file_size > limits.max_file_size:
            raise RepositoryIngestionError(
                f"Archive member exceeds {limits.max_file_size} bytes: {member.filename}"
            )
        if total_size > limits.max_total_size:
            raise RepositoryIngestionError(f"Archive expands beyond {limits.max_total_size} bytes")
        yield member, path


def _extract_zip(archive_path: Path, destination: Path, limits: IngestionLimits) -> None:
    if archive_path.stat().st_size > limits.max_archive_size:
        raise RepositoryIngestionError(
            f"Archive exceeds {limits.max_archive_size} compressed bytes"
        )
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = list(_validated_members(archive, limits))
            for member, relative_path in members:
                output = destination.joinpath(*relative_path.parts)
                output.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, output.open("wb") as target:
                    while chunk := source.read(64 * 1024):
                        target.write(chunk)
    except zipfile.BadZipFile as exc:
        raise RepositoryIngestionError(f"Invalid ZIP archive: {archive_path}") from exc


@contextmanager
def prepare_repository(
    target: str | Path, *, limits: IngestionLimits | None = None
) -> Iterator[PreparedRepository]:
    source = Path(target).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Scan target does not exist: {source}")
    if source.is_dir() or source.suffix.lower() != ".zip":
        yield PreparedRepository(root=source, source=source, from_archive=False)
        return

    effective_limits = limits or IngestionLimits()
    with tempfile.TemporaryDirectory(prefix="ecdat-") as temporary:
        root = Path(temporary) / "repository"
        root.mkdir()
        _extract_zip(source, root, effective_limits)
        yield PreparedRepository(root=root, source=source, from_archive=True)
