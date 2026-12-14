from __future__ import annotations

import io
import json
import logging
import sys

from pypdf import PdfReader, overwrite_configuration

MAX_PAGES = 300
MAX_TEXT = 6 * 1024 * 1024


def extract(data: bytes) -> dict:
    # Bound decoded streams within the isolated worker, including on macOS.
    overwrite_configuration(
        zlib_maximum_output_length=16 * 1024 * 1024,
        maximum_declared_stream_length=16 * 1024 * 1024,
        array_based_stream_maximum_output_length=16 * 1024 * 1024,
        stream_decoding_work_maximum_length=64 * 1024 * 1024,
        jbig2dec_binary=None,
    )
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted or not 0 < len(reader.pages) <= MAX_PAGES:
        raise ValueError("unsupported encryption or PDF page count")
    pages = []
    length = 0
    for page in reader.pages:
        content = page.extract_text(extraction_mode="layout")
        length += len(content)
        if length > MAX_TEXT:
            raise ValueError("extracted PDF text exceeds limit")
        pages.append(content)
    outline = []

    def visit(entries: list, depth: int) -> None:
        if depth > 20:
            raise ValueError("PDF outline is too deeply nested")
        for entry in entries:
            if isinstance(entry, list):
                visit(entry, depth + 1)
            else:
                page = reader.get_destination_page_number(entry)
                if page is not None and 0 <= page < len(pages):
                    outline.append([str(entry.title)[:500], page + 1, depth])
            if len(outline) > 2000:
                raise ValueError("PDF outline exceeds limit")

    visit(reader.outline, 1)
    labels = reader.page_labels if "/PageLabels" in reader.root_object else None
    return {"pages": pages, "outline": outline, "labels": labels}


def _worker() -> int:
    logging.disable(logging.CRITICAL)
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (22, 24))
    except (ImportError, OSError, ValueError):
        pass
    try:
        result = extract(sys.stdin.buffer.read())
    except Exception:
        # Parser exception text may contain data from the untrusted document.
        return 1
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker())
