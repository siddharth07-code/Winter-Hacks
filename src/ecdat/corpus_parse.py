from __future__ import annotations

import bisect
import json
import re
import subprocess
import sys

from .corpus_fetch import MAX_DOWNLOAD_BYTES, CorpusError
from .corpus_registry import Source

PARSER_VERSION = 1
_RFC_HEADING = re.compile(
    r"^(?:Appendix[ \t]+)?(?P<number>\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)"
    r"\.[ \t]{2,}(?P<title>\S[^\r\n\f]*)",
    re.MULTILINE,
)
_PDF_HEADING = re.compile(
    r"^\s{0,6}(?P<number>\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)(?:\.)?"
    r"[ \t]{2,}(?P<title>[A-Z][^\n]*)$",
    re.MULTILINE,
)


def _rfc(source: Source, body: bytes) -> dict:
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CorpusError("invalid RFC text encoding") from exc
    number = re.escape(source.identifier.split()[-1])
    header = re.search(rf"^Request for Comments:[ \t]+{number}\b", text[:1800], re.MULTILINE)
    if not header or "\x00" in text:
        raise CorpusError("RFC header does not match the source registry")
    sections = []
    seen: set[str] = set()
    page_breaks = [match.start() for match in re.finditer("\f", text)]
    for match in _RFC_HEADING.finditer(text, header.end()):
        identifier = match["number"]
        title = match["title"].strip()
        if identifier in seen or "..." in title:
            continue
        # Numeric headings in appendices or code samples must have an actual section parent.
        parent = identifier.rpartition(".")[0]
        if parent and parent not in seen:
            continue
        seen.add(identifier)
        anchor = "appendix" if identifier[0].isalpha() else "section"
        sections.append(
            {
                "id": identifier,
                "parent_id": parent or None,
                "title": title,
                "start_char": match.start(),
                "end_char": len(text),
                "citation_url": f"{source.canonical_url}#{anchor}-{identifier}",
            }
        )
    if not sections or sections[0]["id"] != "1":
        raise CorpusError("no RFC section hierarchy found")
    for index, section in enumerate(sections):
        if index + 1 < len(sections):
            section["end_char"] = sections[index + 1]["start_char"]
        if page_breaks:
            section["page_start"] = bisect.bisect_left(page_breaks, section["start_char"]) + 1
            end = text[: section["end_char"]].rstrip()
            section["page_end"] = bisect.bisect_left(page_breaks, len(end)) + 1
    return {
        "sections": sections,
        "page_count": len(text.rstrip().split("\f")) if page_breaks else None,
    }


def _pdf(source: Source, body: bytes) -> dict:
    if not body.startswith(b"%PDF-"):
        raise CorpusError("invalid PDF header")
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-m", "ecdat.corpus_pdf"],
            input=body,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CorpusError("PDF extraction timed out") from exc
    if result.returncode:
        raise CorpusError("PDF could not be safely extracted")
    parsed = json.loads(result.stdout)
    pages = parsed["pages"]
    front = re.sub(r"\s+", "", "".join(pages[:9])).casefold()
    if source.identifier.casefold() not in front:
        raise CorpusError("PDF identifier does not match the source registry")
    outline = parsed["outline"]
    if not outline:
        seen: set[str] = set()
        for page, content in enumerate(pages, 1):
            for match in _PDF_HEADING.finditer(content):
                number = match["number"]
                if "..." not in match["title"] and number not in seen:
                    seen.add(number)
                    outline.append(
                        [f"{number} {match['title'].strip()}", page, number.count(".") + 1]
                    )
    if not outline:
        raise CorpusError("no PDF section hierarchy found")
    sections = []
    parents: list[tuple[int, str]] = []
    for index, (title, page, depth) in enumerate(outline):
        # Some publisher bookmarks share a page with the next heading.
        end = outline[index + 1][1] if index + 1 < len(outline) else len(pages)
        while parents and parents[-1][0] >= depth:
            parents.pop()
        identifier = f"heading-{index + 1}"
        sections.append(
            {
                "id": identifier,
                "parent_id": parents[-1][1] if parents else None,
                "title": title,
                "page_start": page,
                "page_end": max(page, end),
                "citation_url": f"{source.download_url}#page={page}",
            }
        )
        parents.append((depth, identifier))
    labels = parsed["labels"]
    return {
        "sections": sections,
        "page_count": len(pages),
        "pages": [
            {"page": index, "label": labels[index - 1] if labels else None, "text": content}
            for index, content in enumerate(pages, 1)
        ],
    }


def parse(source: Source, body: bytes) -> dict:
    if not 0 < len(body) <= MAX_DOWNLOAD_BYTES:
        raise CorpusError("document is empty or exceeds byte limit")
    return _pdf(source, body) if source.format == "pdf" else _rfc(source, body)
