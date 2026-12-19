from __future__ import annotations

import re
import stat
import struct
import tempfile
import unicodedata
import zipfile
import zlib
from bisect import bisect_left
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

IGNORED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    ".cache",
    ".gradle",
    ".mypy_cache",
    ".next",
    ".pytest_cache",
    ".ruff_cache",
    ".turbo",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "coverage",
    "vendor",
}


class RepositoryIngestionError(ValueError):
    """Raised when a repository archive is unsafe or exceeds configured limits."""


class RepositoryLimitError(RepositoryIngestionError):
    """Raised when an archive exceeds a configured ingestion budget."""


@dataclass(frozen=True, slots=True)
class IngestionLimits:
    max_files: int = 10_000
    max_file_size: int = 5 * 1024 * 1024
    max_total_size: int = 100 * 1024 * 1024
    max_archive_size: int = 50 * 1024 * 1024
    max_members: int | None = 50_000
    strict_member_names: bool = True
    max_compression_ratio: int | None = 200


_CENTRAL_ENTRY = struct.Struct("<4s24xHHH12x")
_CENTRAL_LIMIT = 16 * 1024 * 1024
_RATIO_FLOOR = 256 * 1024


@dataclass(frozen=True, slots=True)
class PreparedRepository:
    root: Path
    source: Path
    from_archive: bool


def is_ignored_path(path: PurePosixPath | Path) -> bool:
    return any(part in IGNORED_DIRECTORIES for part in path.parts)


_DEVICE_NAME = re.compile(
    r"(?:CON|CONIN\$|CONOUT\$|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", re.IGNORECASE
)


def _safe_member_path(name: str, *, strict: bool = False) -> PurePosixPath:
    if not name or "\\" in name:
        raise RepositoryIngestionError(f"Unsafe ZIP member path: {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise RepositoryIngestionError(f"Unsafe ZIP member path: {name!r}")
    if strict and (
        any(char in '<>:"|?*' for char in name)
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
        or any(part in {"", "."} for part in name.removesuffix("/").split("/"))
        or any(
            part.endswith((" ", ".")) or _DEVICE_NAME.fullmatch(part.partition(".")[0].rstrip())
            for part in path.parts
        )
    ):
        raise RepositoryIngestionError("Archive contains an unsafe member name")
    return path


def _check_central_directory(source: BinaryIO, max_members: int) -> None:
    # Use zipfile's footer reader so the bounds also cover ZIP64 and archive comments.
    footer = zipfile._EndRecData(source)
    if not footer or footer[zipfile._ECD_DISK_NUMBER] or footer[zipfile._ECD_DISK_START]:
        raise RepositoryIngestionError("Invalid or multi-disk ZIP archive")
    size = footer[zipfile._ECD_SIZE]
    count = footer[zipfile._ECD_ENTRIES_TOTAL]
    if size > _CENTRAL_LIMIT or count > max_members:
        raise RepositoryLimitError("Archive has too much ZIP metadata")
    end = footer[zipfile._ECD_LOCATION]
    if footer[zipfile._ECD_SIGNATURE] == zipfile.stringEndArchive64:
        source.seek(end)
        if source.read(4) == zipfile.stringEndArchive:
            # Older Python releases report the location of the classic footer for ZIP64.
            end -= zipfile.sizeEndCentDir64 + zipfile.sizeEndCentDir64Locator
    if end < size:
        raise RepositoryIngestionError("Invalid ZIP central directory")
    source.seek(end - size)
    central = source.read(size)
    if len(central) != size:
        raise RepositoryIngestionError("Truncated ZIP central directory")
    offset = actual = 0
    while offset < size:
        if offset + _CENTRAL_ENTRY.size > size:
            raise RepositoryIngestionError("Truncated ZIP directory entry")
        signature, name, extra, comment = _CENTRAL_ENTRY.unpack_from(central, offset)
        if signature != zipfile.stringCentralDir:
            raise RepositoryIngestionError("Invalid ZIP directory entry")
        actual += 1
        if actual > max_members:
            raise RepositoryLimitError("Archive has too many entries")
        offset += _CENTRAL_ENTRY.size + name + extra + comment
    if offset != size or actual != count:
        raise RepositoryIngestionError("Inconsistent ZIP central directory")


def _validated_members(
    archive: zipfile.ZipFile, limits: IngestionLimits
) -> Iterator[tuple[zipfile.ZipInfo, PurePosixPath | None]]:
    file_count = 0
    total_size = 0
    members = archive.infolist()
    paths: dict[str, bool] = {}
    directories: set[PurePosixPath] = set()
    for member in members:
        name = member.orig_filename if limits.strict_member_names else member.filename
        path = _safe_member_path(name, strict=limits.strict_member_names)
        skipped = member.is_dir() or is_ignored_path(path)
        if skipped and not limits.strict_member_names:
            continue
        if member.flag_bits & 0x1:
            raise RepositoryIngestionError("Encrypted ZIP archives are not supported")
        mode = stat.S_IFMT(member.external_attr >> 16)
        if mode == stat.S_IFLNK:
            raise RepositoryIngestionError(f"ZIP symlinks are not allowed: {member.filename}")
        if limits.strict_member_names:
            expected_type = stat.S_IFDIR if member.is_dir() else stat.S_IFREG
            if mode not in {0, expected_type} or member.is_dir() and member.file_size:
                raise RepositoryIngestionError("Archive contains a non-regular entry")
            if member.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                raise RepositoryIngestionError("Unsupported ZIP compression method")
            if (
                member.compress_type == zipfile.ZIP_STORED
                and member.compress_size != member.file_size
            ):
                raise RepositoryIngestionError("Inconsistent size for a stored ZIP member")
            portable_path = unicodedata.normalize("NFC", path.as_posix()).casefold()
            if portable_path in paths:
                raise RepositoryIngestionError("Archive contains duplicate paths")
            paths[portable_path] = member.is_dir()
        ratio = limits.max_compression_ratio
        if ratio is not None and member.file_size > max(_RATIO_FLOOR, member.compress_size * ratio):
            raise RepositoryIngestionError("Archive exceeds its compression-ratio limit")
        if skipped:
            yield member, None
            continue

        file_count += 1
        total_size += member.file_size
        if file_count > limits.max_files:
            raise RepositoryLimitError(f"Archive contains more than {limits.max_files} files")
        if member.file_size > limits.max_file_size:
            raise RepositoryLimitError(f"Archive member exceeds {limits.max_file_size} bytes")
        if total_size > limits.max_total_size:
            raise RepositoryLimitError(f"Archive expands beyond {limits.max_total_size} bytes")
        if limits.strict_member_names and limits.max_members is not None:
            for parent in path.parents:
                if not parent.parts or parent in directories:
                    break
                directories.add(parent)
                if file_count + len(directories) > limits.max_members:
                    raise RepositoryLimitError("Archive would create too many paths")
            if file_count + len(directories) > limits.max_members:
                raise RepositoryLimitError("Archive would create too many paths")
        yield member, path

    ordered = sorted(paths)
    for name, directory in paths.items():
        if not directory:
            prefix = name + "/"
            descendant = bisect_left(ordered, prefix)
            if descendant < len(ordered) and ordered[descendant].startswith(prefix):
                raise RepositoryIngestionError("Archive contains a file used as a directory")


def _extract_zip(archive_path: Path, destination: Path, limits: IngestionLimits) -> None:
    if archive_path.stat().st_size > limits.max_archive_size:
        raise RepositoryLimitError(f"Archive exceeds {limits.max_archive_size} compressed bytes")
    try:
        with archive_path.open("rb") as archive_file:
            if limits.max_members is not None:
                _check_central_directory(archive_file, limits.max_members)
            with zipfile.ZipFile(archive_file) as archive:
                _extract_members(archive, destination, limits)
    except (zipfile.BadZipFile, zlib.error, UnicodeError) as exc:
        raise RepositoryIngestionError(f"Invalid ZIP archive: {archive_path}") from exc


def _extract_members(archive: zipfile.ZipFile, destination: Path, limits: IngestionLimits) -> None:
    members = list(_validated_members(archive, limits))
    total_written = 0
    for member, relative_path in members:
        with archive.open(member) as source:
            if relative_path is None:
                continue
            output = destination.joinpath(*relative_path.parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with output.open("wb") as target:
                while chunk := source.read(64 * 1024):
                    written += len(chunk)
                    total_written += len(chunk)
                    if written > limits.max_file_size or total_written > limits.max_total_size:
                        raise RepositoryLimitError("Archive expanded beyond its extraction budget")
                    target.write(chunk)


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
