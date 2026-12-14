from __future__ import annotations

import subprocess
import sys
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .corpus_registry import SOURCES, Source

MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024
DOWNLOAD_TIMEOUT = 30


class CorpusError(ValueError):
    pass


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read(source: Source) -> bytes:
    request = Request(
        source.download_url,
        headers={"User-Agent": "Qyphra corpus ingestion", "Accept-Encoding": "identity"},
    )
    media_type = "application/pdf" if source.format == "pdf" else "text/plain"
    try:
        with build_opener(_NoRedirects()).open(request, timeout=10) as response:
            if response.geturl() != source.download_url or response.status != 200:
                raise CorpusError("unexpected download URL or HTTP status")
            if response.headers.get_content_type() != media_type:
                raise CorpusError("unexpected response media type")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise CorpusError("unsupported response encoding")
            declared = response.headers.get("Content-Length")
            if declared is not None and (
                not declared.isascii()
                or not declared.isdecimal()
                or len(declared) > 10
                or int(declared) > MAX_DOWNLOAD_BYTES
            ):
                raise CorpusError("download exceeds limit or has an invalid length")
            pieces: list[bytes] = []
            size = 0
            while chunk := response.read(min(64 * 1024, MAX_DOWNLOAD_BYTES - size + 1)):
                size += len(chunk)
                if size > MAX_DOWNLOAD_BYTES:
                    raise CorpusError("download exceeds byte limit")
                pieces.append(chunk)
    except URLError as exc:
        code = getattr(exc, "code", None)
        raise CorpusError(
            f"download failed (HTTP {code})" if code else "download unavailable"
        ) from exc
    except (OSError, HTTPException) as exc:
        raise CorpusError("download unavailable") from exc
    if declared is not None and size != int(declared):
        raise CorpusError("incomplete download")
    return b"".join(pieces)


def download(source: Source) -> bytes:
    if SOURCES.get(source.id) != source:
        raise CorpusError("source is not allowlisted")
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-m", "ecdat.corpus_fetch", source.id],
            capture_output=True,
            timeout=DOWNLOAD_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CorpusError("download timed out") from exc
    if result.returncode:
        raise CorpusError(
            result.stderr.decode("utf-8", errors="replace").strip()[:180] or "download failed"
        )
    return result.stdout


def _worker() -> int:
    try:
        body = _read(SOURCES[sys.argv[1]])
    except (CorpusError, KeyError, IndexError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    sys.stdout.buffer.write(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker())
