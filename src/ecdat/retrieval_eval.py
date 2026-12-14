from __future__ import annotations

import json
from pathlib import Path

from .corpus_fetch import CorpusError
from .retrieval import METHODS, RetrievalIndex


def load_queries(path: Path) -> list[dict]:
    try:
        queries = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CorpusError("invalid evaluation queries JSON") from exc
    if not isinstance(queries, list) or not queries:
        raise CorpusError("evaluation requires at least one query with labeled citations")
    identifiers = set()
    for case in queries:
        if not isinstance(case, dict):
            raise CorpusError("invalid evaluation case")
        identifier, query, citations = case.get("id"), case.get("query"), case.get("citations")
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in identifiers
            or not isinstance(query, str)
            or not query.strip()
            or not isinstance(citations, list)
            or not citations
            or any(not isinstance(citation, str) or "#" not in citation for citation in citations)
        ):
            raise CorpusError("evaluation cases require a unique ID, query, and expected citations")
        identifiers.add(identifier)
    return queries


def evaluate(index: RetrievalIndex, queries: list[dict]) -> dict:
    available = {chunk.citation_url for chunk in index.chunks}
    if missing := sorted({url for case in queries for url in case["citations"]} - available):
        raise CorpusError("expected citations absent from the index: " + ", ".join(missing))
    methods = {}
    for method in METHODS:
        totals = {"recall": 0.0, "reciprocal_rank": 0.0}
        cases = []
        for case in queries:
            expected = set(case["citations"])
            retrieved = index.search(case["query"], method, 5)
            top = [result["citation_url"] for result in retrieved]
            hits = expected.intersection(top)
            rank = next((i for i, citation in enumerate(top, 1) if citation in hits), None)
            recall = len(hits) / len(expected)
            reciprocal_rank = 1 / rank if rank else 0.0
            totals["recall"] += recall
            totals["reciprocal_rank"] += reciprocal_rank
            cases.append(
                {
                    "id": case["id"],
                    "query": case["query"],
                    "recall@5": recall,
                    "reciprocal_rank@5": reciprocal_rank,
                    "missed": sorted(expected - hits),
                    "retrieved": top,
                }
            )
        methods[method] = {
            "recall@5": round(totals["recall"] / len(queries), 6),
            "mrr@5": round(totals["reciprocal_rank"] / len(queries), 6),
            "cases": cases,
        }
    return {"queries": len(queries), "methods": methods}
