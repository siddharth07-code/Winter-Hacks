from __future__ import annotations

import bisect
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .corpus import _valid_snapshot
from .corpus_fetch import CorpusError
from .corpus_registry import SOURCES, Source

_MAX_WORDS = 220
_OVERLAP = 40
# Used for indexing and heading alignment only. Returned excerpts retain source text.
_WORDS = re.compile(r"\S+")


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str
    text: str
    source_id: str
    publication: str
    revision: str
    status: str
    superseded_by: str | None
    sha256: str
    section_id: str | None
    heading: str | None
    hierarchy: tuple[str, ...]
    page_start: int | None
    page_end: int | None
    citation_url: str
    start_char: int
    end_char: int


def snapshot_digest(manifest: dict) -> str:
    selected = [
        (key, item["active"], item["versions"][item["active"]].get("index_sha256"))
        for key, item in sorted(manifest["documents"].items())
    ]
    if not selected:
        raise CorpusError("the local corpus is empty; ingest standards before building an index")
    return hashlib.sha256(json.dumps(selected).encode()).hexdigest()


def _windows(text: str, begin: int, end: int):
    matches = list(_WORDS.finditer(text, begin, end))
    for offset in range(0, len(matches), _MAX_WORDS - _OVERLAP):
        window = matches[offset : offset + _MAX_WORDS]
        yield window[0].start(), window[-1].end()
        if offset + _MAX_WORDS >= len(matches):
            break


def _hierarchy(section: dict | None, by_id: dict[str, dict]) -> tuple[str, ...]:
    trail = []
    while section and len(trail) < 32:
        trail.append(section["title"])
        section = by_id.get(section["parent_id"])
    return tuple(reversed(trail))


def _title_offset(text: str, title: str, start: int) -> int | None:
    words = re.findall(r"\w+", title)
    if not words:
        return None
    pattern = r"^[ \t]*" + r"[\W_]+".join(map(re.escape, words)) + r"(?=[ \t]*[.:]?[ \t]*$)"
    hit = re.compile(pattern, re.MULTILINE | re.IGNORECASE).search(text, start)
    return hit.start() if hit else None


def _pdf_spans(index: dict):
    starts = defaultdict(list)
    for section in index["sections"]:
        starts[section["page_start"]].append(section)
    inherited = None
    for page in index["pages"]:
        number, text = page["page"], page["text"]
        headings = starts[number]
        if not headings:
            yield text, 0, len(text), inherited, number
            continue
        positions = []
        for heading in headings:
            offset = _title_offset(text, heading["title"], positions[-1] + 1 if positions else 0)
            if offset is None:
                break
            positions.append(offset)
        if len(positions) == len(headings):
            boundaries = [0, *positions, len(text)]
            for begin, end, section in zip(
                boundaries[:-1], boundaries[1:], [inherited, *headings], strict=True
            ):
                yield text, begin, end, section, number
        else:
            # A shared page remains citable even when the outline cannot locate its heading.
            yield text, 0, len(text), None, number
        inherited = headings[-1]


def _chunks(source: Source, digest: str, body: str, index: dict):
    sections = index["sections"]
    by_id = {section["id"]: section for section in sections}
    if source.format == "pdf":
        spans = _pdf_spans(index)
        page_breaks = []
    else:
        spans = (
            (body, section["start_char"], section["end_char"], section, None)
            for section in sections
        )
        page_breaks = [hit.start() for hit in re.finditer("\f", body)]
    for text, begin, end, section, page in spans:
        hierarchy = _hierarchy(section, by_id)
        for start, stop in _windows(text, begin, end):
            section_id = section["id"] if section else None
            if page is not None:
                citation = f"{source.download_url}#page={page}"
                first = last = page
            else:
                citation = section["citation_url"]
                first = bisect.bisect_left(page_breaks, start) + 1 if page_breaks else None
                last = bisect.bisect_left(page_breaks, stop) + 1 if page_breaks else None
            yield Chunk(
                f"{source.id}/{digest}/{page or 0}/{start}",
                text[start:stop],
                source.id,
                source.title,
                source.revision,
                source.status,
                source.superseded_by,
                digest,
                section_id,
                hierarchy[-1] if hierarchy else None,
                hierarchy,
                first,
                last,
                citation,
                start,
                stop,
            )


def corpus_chunks(root: Path, manifest: dict) -> list[Chunk]:
    chunks = []
    for source_id, item in sorted(manifest["documents"].items()):
        source = SOURCES.get(source_id)
        digest = item["active"]
        snapshot = item["versions"][digest]
        if source is None or not _valid_snapshot(root, source, digest, snapshot):
            raise CorpusError(f"{source_id}: cached source failed integrity validation")
        index = json.loads((root / "documents" / source_id / f"{digest}.json").read_bytes())
        body = (
            (root / "objects" / digest).read_bytes().decode("utf-8")
            if source.format == "txt"
            else ""
        )
        chunks.extend(_chunks(source, digest, body, index))
        if len(chunks) > 6000:
            raise CorpusError("retrieval chunk limit exceeded")
    if not chunks:
        raise CorpusError("no searchable text in cached sources")
    return chunks
