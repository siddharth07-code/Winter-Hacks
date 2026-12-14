from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from ecdat.corpus import ingest
from ecdat.corpus_fetch import CorpusError
from ecdat.corpus_registry import SOURCES
from ecdat.retrieval import METHODS, build_index, open_index
from ecdat.retrieval_chunks import _chunks
from ecdat.retrieval_eval import evaluate, load_queries

RFC = (
    b"Request for Comments: 8446\n"
    b"1.  Connection\nThe handshake derives ephemeral secrets.\n"
    b"1.1.  Key agreement\nEphemeral secrets support forward secrecy.\n"
    b"2.  Encoding\nCertificate serialization uses DER.\n"
)


def _index(root: Path):
    ingest(root, ["rfc-8446"], fetch=lambda _: RFC)
    build_index(root)
    return open_index(root)


def test_sparse_semantic_and_fusion_keep_citation_and_supersession(tmp_path: Path) -> None:
    index = _index(tmp_path)
    literal = index.search("handshake", "bm25")
    semantic = index.search("handshake", "semantic")
    assert [result["section_id"] for result in literal] == ["1"]
    assert "1.1" in [result["section_id"] for result in semantic]
    for method in METHODS:
        hits = index.search("certificate", method)
        assert hits[0]["section_id"] == "2"
        assert hits[0]["source_id"] == "rfc-8446"
        assert hits[0]["status"] == "superseded" and hits[0]["superseded_by"] == "rfc-9846"
        assert hits[0]["revision"] == "RFC 8446"
        assert len(hits[0]["sha256"]) == 64
        assert hits[0]["citation_url"].endswith("#section-2")
        assert hits[0]["text"] == RFC.decode()[hits[0]["start_char"] : hits[0]["end_char"]]


def test_retrieval_index_is_repeatable_and_detects_stale_manifest(tmp_path: Path) -> None:
    first = _index(tmp_path)
    build_index(tmp_path)
    second = open_index(tmp_path)
    for method in METHODS:
        assert first.search("ephemeral secrets", method) == second.search(
            "ephemeral secrets", method
        )
        assert second.search("madeupunseenword", method) == []
    ingest(tmp_path, ["rfc-8446"], refresh=True, fetch=lambda _: RFC + b"Corrected text.\n")
    with pytest.raises(CorpusError, match="stale"):
        open_index(tmp_path)


def test_overlapping_rfc_chunks_stay_within_the_leaf_section(tmp_path: Path) -> None:
    body = RFC.replace(b"The handshake derives ephemeral secrets.", b"handshake " * 410)
    ingest(tmp_path, ["rfc-8446"], fetch=lambda _: body)
    build_index(tmp_path)
    index = open_index(tmp_path)
    context = [chunk for chunk in index.chunks if chunk.section_id == "1"]
    assert len(context) == 3
    assert context[0].end_char > context[1].start_char
    assert all("Key agreement" not in chunk.text for chunk in context)
    assert len(index.search("handshake", "bm25")) == 1


def test_pdf_chunks_use_exact_page_and_do_not_invent_shared_page_heading() -> None:
    source = SOURCES["fips-203"]
    sections = [
        {"id": "a", "parent_id": None, "title": "Getting started", "page_start": 1},
        {"id": "b", "parent_id": "a", "title": "Cryptographic requirements", "page_start": 1},
        {"id": "c", "parent_id": None, "title": "Configuration", "page_start": 2},
        {"id": "d", "parent_id": "c", "title": "Not extracted", "page_start": 2},
    ]
    first = "Getting started\nKeep the file.\nCryptographic requirements\nVerify the signature."
    second = "Configuration\nUnknown boundary on this page."
    chunks = list(
        _chunks(
            source,
            "a" * 64,
            "",
            {
                "sections": sections,
                "pages": [{"page": 1, "text": first}, {"page": 2, "text": second}],
            },
        )
    )
    assert chunks[0].section_id == "a" and "Verify" not in chunks[0].text
    assert chunks[1].hierarchy == ("Getting started", "Cryptographic requirements")
    assert chunks[2].section_id is None and chunks[2].citation_url.endswith("#page=2")
    assert all(chunk.page_start == chunk.page_end for chunk in chunks)
    assert chunks[1].text == first[chunks[1].start_char : chunks[1].end_char]


def test_rrf_combines_ranks_independent_of_raw_scores(tmp_path: Path) -> None:
    index = _index(tmp_path)
    results = index._combine([(0, 1_000.0), (1, 1.0)], [(2, 0.9), (1, 0.1)])
    assert results[0] == (1, 2 / 62)
    assert results[1:] == [(0, 1 / 61), (2, 1 / 61)]


def test_eval_metrics_and_multiple_expected_citations(tmp_path: Path) -> None:
    first, second, third = (f"https://example.test/doc#section-{i}" for i in range(1, 4))
    file = tmp_path / "queries.json"
    file.write_text(
        f'[{{"id":"one","query":"evidence","citations":["{first}","{second}"]}}]',
        encoding="utf-8",
    )
    index = SimpleNamespace(
        chunks=[SimpleNamespace(citation_url=url) for url in (first, second, third)],
        search=lambda *_: [{"citation_url": third}, {"citation_url": first}],
    )
    outcome = evaluate(index, load_queries(file))
    for method in METHODS:
        score = outcome["methods"][method]
        assert score["recall@5"] == score["mrr@5"] == 0.5
        assert score["cases"][0]["missed"] == [second]
