from __future__ import annotations

import io
import json
from dataclasses import replace
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ecdat.corpus import ingest, load_manifest
from ecdat.corpus_fetch import CorpusError, _read, download
from ecdat.corpus_parse import parse
from ecdat.corpus_registry import SOURCES

RFC = SOURCES["rfc-5280"]
PDF = SOURCES["fips-203"]
TEXT = (
    b"Request for Comments: 5280\n"
    b"Contents\n   1.  Introduction ... 1\n"
    b"1.  Introduction\nA verifier MUST examine the evidence.\n"
    b"\f\n1.1.  Evidence\nImplementations MUST NOT guess.\n"
    b"2.  Security Considerations\nAdditional discussion.\n"
)


def _pdf_bytes(*, encrypted: bool = False) -> bytes:
    writer = PdfWriter()
    for title, text in (
        ("Overview", PDF.identifier),
        ("Requirements", "A recipient SHALL verify the result."),
    ):
        page = writer.add_blank_page(width=500, height=500)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 400 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
        writer.add_outline_item(title, len(writer.pages) - 1)
    if encrypted:
        writer.encrypt("fixture-password")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_rfc_offsets_citations_and_normative_text() -> None:
    record = parse(RFC, TEXT)
    second = record["sections"][1]
    assert second["parent_id"] == "1"
    assert second["page_start"] == 2 and record["page_count"] == 2
    assert second["citation_url"].endswith("rfc5280.html#section-1.1")
    assert "MUST NOT guess" in TEXT.decode()[second["start_char"] : second["end_char"]]
    assert "Additional discussion" not in TEXT.decode()[second["start_char"] : second["end_char"]]


def test_pdf_cites_physical_page_and_retains_original_text() -> None:
    record = parse(PDF, _pdf_bytes())
    last = record["sections"][-1]
    assert record["page_count"] == 2
    assert last["title"] == "Requirements"
    assert last["page_start"] == 2 and last["citation_url"] == PDF.download_url + "#page=2"
    assert "SHALL verify" in record["pages"][1]["text"]


@pytest.mark.parametrize(
    "data", [b"<html>Error</html>", b"\xff", b"Request for Comments: 4055\n1.  Intro\n"]
)
def test_malformed_or_unexpected_rfc(data: bytes) -> None:
    with pytest.raises(CorpusError):
        parse(RFC, data)


def test_malformed_or_encrypted_pdf() -> None:
    for data in (b"%PDF-1.7\ntruncated", _pdf_bytes(encrypted=True)):
        with pytest.raises(CorpusError, match="safely extracted"):
            parse(PDF, data)


def test_cached_and_duplicate_refresh_are_idempotent(tmp_path: Path) -> None:
    def must_not_fetch(_source):
        pytest.fail("cached ingest contacted the network")

    first = ingest(tmp_path, [RFC.id, RFC.id], fetch=lambda _: TEXT)
    assert [item["status"] for item in first["results"]] == ["ingested"]
    manifest_path = tmp_path / "manifest.json"
    before = manifest_path.read_bytes()
    assert ingest(tmp_path, [RFC.id], fetch=must_not_fetch)["results"][0]["status"] == "cached"
    duplicate = ingest(tmp_path, [RFC.id], refresh=True, fetch=lambda _: TEXT)
    assert duplicate["results"][0]["status"] == "unchanged"
    assert manifest_path.read_bytes() == before
    record = load_manifest(tmp_path)["documents"][RFC.id]
    assert len(list((tmp_path / "objects").iterdir())) == 1
    snapshot = record["versions"][record["active"]]
    assert snapshot["source"]["publication_date"] == "2008-05"
    assert snapshot["source"]["canonical_url"] == RFC.canonical_url
    assert snapshot["retrieved_at"].endswith("+00:00")
    assert (tmp_path / snapshot["raw_path"]).read_bytes() == TEXT
    index = json.loads((tmp_path / snapshot["index_path"]).read_bytes())
    assert index["sha256"] == record["active"]
    assert index["sections"][0]["citation_url"] == RFC.canonical_url + "#section-1"


def test_refresh_retains_prior_versions_and_failed_documents(tmp_path: Path) -> None:
    ingest(tmp_path, [RFC.id], fetch=lambda _: TEXT)
    updated = ingest(tmp_path, [RFC.id], refresh=True, fetch=lambda _: TEXT + b"Update.\n")
    assert updated["results"][0]["status"] == "updated"
    before = load_manifest(tmp_path)
    assert len(before["documents"][RFC.id]["versions"]) == 2

    def unavailable(_source):
        raise CorpusError("download unavailable")

    failed = ingest(tmp_path, [RFC.id, PDF.id], refresh=True, fetch=unavailable)
    assert [entry["status"] for entry in failed["results"]] == ["failed", "failed"]
    assert load_manifest(tmp_path) == before


def test_allowlist_rejects_unregistered_ids_and_urls(tmp_path: Path) -> None:
    with pytest.raises(CorpusError, match="unknown source IDs"):
        ingest(tmp_path, ["../etc/hosts"])
    with pytest.raises(CorpusError, match="not allowlisted"):
        download(replace(RFC, download_url="http://127.0.0.1/"))


def test_cache_detects_modified_index_and_refresh_repairs_it(tmp_path: Path) -> None:
    ingest(tmp_path, [RFC.id], fetch=lambda _: TEXT)
    document = load_manifest(tmp_path)["documents"][RFC.id]
    original = document["versions"][document["active"]]
    (tmp_path / original["index_path"]).write_text("tampered", encoding="utf-8")
    cached = ingest(tmp_path, [RFC.id], fetch=lambda _: pytest.fail("unexpected fetch"))
    assert cached["results"][0]["status"] == "failed"
    refreshed = ingest(tmp_path, [RFC.id], refresh=True, fetch=lambda _: TEXT)
    assert refreshed["results"][0]["sha256"] == document["active"]
    assert (tmp_path / original["index_path"]).read_text(encoding="utf-8") != "tampered"


def test_download_rejects_oversized_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response(io.BytesIO):
        status = 200

        def geturl(self) -> str:
            return RFC.download_url

    from email.message import Message

    response = Response(b"over limit")
    response.headers = Message()
    response.headers["Content-Type"] = "text/plain"

    class Opener:
        def open(self, *_args, **_kwargs):
            return response

    monkeypatch.setattr("ecdat.corpus_fetch.MAX_DOWNLOAD_BYTES", 4)
    monkeypatch.setattr("ecdat.corpus_fetch.build_opener", lambda _: Opener())
    with pytest.raises(CorpusError, match="byte limit"):
        _read(RFC)
