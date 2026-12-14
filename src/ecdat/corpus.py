from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .corpus_fetch import MAX_DOWNLOAD_BYTES, CorpusError, download
from .corpus_parse import PARSER_VERSION, parse
from .corpus_registry import REGISTRY_VERSION, SOURCES, Source

SCHEMA_VERSION = 1
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_INDEX_BYTES = 40 * 1024 * 1024


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _json(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _read_local(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise CorpusError("local corpus file exceeds byte limit")
    return data


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load_manifest(root: Path) -> dict:
    manifest = root / "manifest.json"
    if not manifest.exists():
        return {
            "schema_version": SCHEMA_VERSION,
            "registry_version": REGISTRY_VERSION,
            "documents": {},
        }
    try:
        value = json.loads(_read_local(manifest, 16 * 1024 * 1024))
        if value["schema_version"] != SCHEMA_VERSION or not isinstance(value["documents"], dict):
            raise CorpusError("unsupported corpus manifest")
        for document in value["documents"].values():
            versions = document["versions"]
            if (
                not isinstance(versions, dict)
                or document["active"] not in versions
                or any(
                    not _SHA256.fullmatch(key) or not isinstance(item, dict)
                    for key, item in versions.items()
                )
            ):
                raise CorpusError("malformed corpus document record")
        return value
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        raise CorpusError("malformed corpus manifest") from exc


def _valid_snapshot(root: Path, source: Source, digest: str, snapshot: dict) -> bool:
    if not _SHA256.fullmatch(digest):
        return False
    try:
        raw = _read_local(root / "objects" / digest, MAX_DOWNLOAD_BYTES)
        index = _read_local(root / "documents" / source.id / f"{digest}.json", _MAX_INDEX_BYTES)
        return (
            _digest(raw) == digest
            and _digest(index) == snapshot["index_sha256"]
            and snapshot.get("parser_version") == PARSER_VERSION
            and _json(snapshot.get("source")) == _json(asdict(source))
        )
    except (CorpusError, OSError, KeyError):
        return False


def _activate(root: Path, manifest: dict, source: Source, digest: str, versions: dict) -> None:
    current = {"active": digest, "versions": versions}
    updated = {
        **manifest,
        "registry_version": REGISTRY_VERSION,
        "documents": {**manifest["documents"], source.id: current},
    }
    _atomic_write(root / "manifest.json", _json(updated))
    manifest.update(updated)


def ingest(
    root: Path,
    ids: Iterable[str] = (),
    *,
    refresh: bool = False,
    fetch: Callable[[Source], bytes] = download,
) -> dict:
    selected = tuple(dict.fromkeys(ids)) or tuple(SOURCES)
    if unknown := set(selected) - SOURCES.keys():
        raise CorpusError("unknown source IDs: " + ", ".join(sorted(unknown)))
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".ingest.lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise CorpusError("corpus already has an ingestion writer") from exc
    os.close(descriptor)
    try:
        manifest = load_manifest(root)
        results = []
        for source_id in selected:
            source = SOURCES[source_id]
            try:
                outcome = _ingest_source(root, manifest, source, refresh, fetch)
            except (CorpusError, OSError) as exc:
                results.append({"id": source_id, "status": "failed", "error": str(exc)})
            else:
                results.append({"id": source_id, **outcome})
        return {"documents": len(manifest["documents"]), "results": results}
    finally:
        lock.unlink()


def _ingest_source(
    root: Path, manifest: dict, source: Source, refresh: bool, fetch: Callable[[Source], bytes]
) -> dict:
    document = manifest["documents"].get(source.id, {"active": None, "versions": {}})
    active = document["active"]
    versions = document["versions"]
    if active and not refresh:
        if not _valid_snapshot(root, source, active, versions[active]):
            raise CorpusError("cached source changed or is corrupt; run corpus refresh")
        return {"status": "cached", "sha256": active, "sections": versions[active]["sections"]}
    body = fetch(source)
    digest = _digest(body)
    existing = versions.get(digest)
    if existing and _valid_snapshot(root, source, digest, existing):
        if digest != active:
            _activate(root, manifest, source, digest, versions)
        return {
            "status": "unchanged" if digest == active else "reactivated",
            "sha256": digest,
            "sections": existing["sections"],
        }

    parsed = parse(source, body)
    raw_path = Path("objects") / digest
    index_path = Path("documents") / source.id / f"{digest}.json"
    source_metadata = asdict(source)
    index = _json(
        {
            **parsed,
            "source": source_metadata,
            "sha256": digest,
            "parser_version": PARSER_VERSION,
        }
    )
    try:
        object_exists = _digest(_read_local(root / raw_path, MAX_DOWNLOAD_BYTES)) == digest
    except (CorpusError, FileNotFoundError):
        object_exists = False
    if not object_exists:
        _atomic_write(root / raw_path, body)
    _atomic_write(root / index_path, index)
    snapshot = {
        "source": source_metadata,
        "retrieved_at": datetime.now(UTC).isoformat(),
        "bytes": len(body),
        "sections": len(parsed["sections"]),
        "pages": parsed["page_count"],
        "raw_path": raw_path.as_posix(),
        "index_path": index_path.as_posix(),
        "index_sha256": _digest(index),
        "parser_version": PARSER_VERSION,
    }
    _activate(root, manifest, source, digest, {**versions, digest: snapshot})
    return {
        "status": "reindexed" if existing else "updated" if active else "ingested",
        "sha256": digest,
        "sections": snapshot["sections"],
    }
