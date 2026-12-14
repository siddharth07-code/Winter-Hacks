from __future__ import annotations

import io
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile

import numpy as np

from .corpus import _atomic_write, load_manifest
from .corpus_fetch import CorpusError
from .retrieval_chunks import Chunk, corpus_chunks, snapshot_digest

Method = Literal["bm25", "semantic", "hybrid"]
METHODS: tuple[Method, ...] = ("bm25", "semantic", "hybrid")
_INDEX_VERSION = 1
_INDEX_NAME = "retrieval-v1.npz"
_RRF_K = 60
_FUSION_DEPTH = 50
_TERMS = re.compile(r"[^\W_]+(?:[.\-][^\W_]+)*", re.UNICODE)
_COMMON = frozenset(
    "a an the and of for or to is are be in on by with as from at it this that these those "
    "can does do how what which when where why who would them they their have has".split()
)


def _tokens(text: str):
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("‑", "-").replace("–", "-")
    for term in _TERMS.findall(normalized):
        if term not in _COMMON and len(term) <= 64:
            yield term
        if "-" in term:
            yield from (
                part for part in term.split("-") if part and part not in _COMMON and len(part) <= 64
            )


def _document_counts(chunk: Chunk) -> Counter:
    return Counter(_tokens(" ".join([chunk.source_id, chunk.heading or "", chunk.text])))


def _normalize(rows: np.ndarray) -> np.ndarray:
    magnitude = np.linalg.norm(rows, axis=-1, keepdims=True)
    return rows / np.where(magnitude == 0, 1, magnitude)


def _semantic_model(counts: list[Counter], df: dict[str, int]):
    # Exclude hapaxes except in small corpora, where they can be useful evidence.
    minimum = 2 if len(counts) >= 20 else 1
    vocabulary = sorted(
        sorted((term for term in df if df[term] >= minimum), key=lambda term: (-df[term], term))[
            :3072
        ]
    )
    positions = {term: index for index, term in enumerate(vocabulary)}
    idf = np.array(
        [math.log((1 + len(counts)) / (1 + df[term])) + 1 for term in vocabulary], dtype=np.float32
    )
    matrix = np.zeros((len(counts), len(vocabulary)), dtype=np.float32)
    for row, counter in enumerate(counts):
        for term, frequency in counter.items():
            if (column := positions.get(term)) is not None:
                matrix[row, column] = 1 + math.log(frequency)
    matrix = _normalize(matrix * idf)
    dimension = min(128, max(1, min(matrix.shape) - 1))
    if min(matrix.shape) == 0:
        return vocabulary, idf, np.zeros((0, len(vocabulary))), np.zeros((len(counts), 0))
    width = min(dimension + 12, min(matrix.shape))
    random = np.random.default_rng(7).standard_normal((matrix.shape[1], width), dtype=np.float32)
    sketch = matrix @ random
    for _ in range(2):
        orthogonal, _ = np.linalg.qr(sketch)
        sketch = matrix @ (matrix.T @ orthogonal)
    orthogonal, _ = np.linalg.qr(sketch)
    _, _, basis = np.linalg.svd(orthogonal.T @ matrix, full_matrices=False)
    basis = basis[:dimension]
    return vocabulary, idf, basis, _normalize(matrix @ basis.T)


class RetrievalIndex:
    def __init__(
        self,
        chunks: list[Chunk],
        vocabulary: list[str],
        idf: np.ndarray,
        basis: np.ndarray,
        vectors: np.ndarray,
    ):
        self.chunks = chunks
        self.vocabulary = {term: index for index, term in enumerate(vocabulary)}
        self.idf = idf
        self.basis = basis
        self.vectors = vectors
        counts = [_document_counts(chunk) for chunk in chunks]
        lengths = [sum(counter.values()) for counter in counts]
        average = sum(lengths) / len(lengths) or 1
        self.postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        for index, counter in enumerate(counts):
            scale = 1.2 * (0.25 + 0.75 * lengths[index] / average)
            for word, frequency in counter.items():
                self.postings[word].append((index, frequency * 2.2 / (frequency + scale)))

    def _bm25(self, query: Counter) -> dict[int, float]:
        scores: dict[int, float] = defaultdict(float)
        for word, count in query.items():
            postings = self.postings.get(word, [])
            if postings:
                weight = math.log1p(
                    (len(self.chunks) - len(postings) + 0.5) / (len(postings) + 0.5)
                )
                for index, frequency in postings:
                    scores[index] += weight * frequency * count
        return scores

    def _semantic(self, query: Counter) -> dict[int, float]:
        weights = np.zeros(len(self.vocabulary), dtype=np.float32)
        for term, frequency in query.items():
            if (column := self.vocabulary.get(term)) is not None:
                weights[column] = (1 + math.log(frequency)) * self.idf[column]
        if not weights.any():
            return {}
        vector = _normalize(self.basis @ weights)
        similarities = self.vectors @ vector
        return {
            int(index): float(similarities[index]) for index in np.flatnonzero(similarities > 1e-6)
        }

    def _rank(self, scores: dict[int, float]) -> list[tuple[int, float]]:
        unique = {}
        for index in sorted(scores, key=lambda i: (-round(scores[i], 6), self.chunks[i].id)):
            unique.setdefault(self.chunks[index].citation_url, (index, scores[index]))
        return list(unique.values())

    def search(self, query: str, method: Method = "hybrid", limit: int = 5) -> list[dict]:
        if method not in METHODS or not 1 <= limit <= _FUSION_DEPTH or len(query) > 4096:
            raise CorpusError("invalid retrieval method, limit, or query length")
        tokens = Counter(_tokens(query))
        if method == "bm25":
            hits = self._rank(self._bm25(tokens))
        elif method == "semantic":
            hits = self._rank(self._semantic(tokens))
        else:
            hits = self._combine(self._rank(self._bm25(tokens)), self._rank(self._semantic(tokens)))
        return [
            {"rank": rank, "score": round(score, 8), **asdict(self.chunks[index])}
            for rank, (index, score) in enumerate(hits[:limit], 1)
        ]

    def _combine(self, *rankings: list[tuple[int, float]]) -> list[tuple[int, float]]:
        totals: dict[str, float] = defaultdict(float)
        excerpts: dict[str, tuple[int, int]] = {}
        for ranking in rankings:
            for rank, (index, _) in enumerate(ranking[:_FUSION_DEPTH], 1):
                citation = self.chunks[index].citation_url
                totals[citation] += 1 / (_RRF_K + rank)
                excerpts[citation] = min(excerpts.get(citation, (rank, index)), (rank, index))
        return [
            (excerpts[citation][1], totals[citation])
            for citation in sorted(totals, key=lambda key: (-totals[key], excerpts[key], key))
        ]


def build_index(root: Path) -> dict:
    manifest = load_manifest(root)
    generation = snapshot_digest(manifest)
    chunks = corpus_chunks(root, manifest)
    counts = [_document_counts(chunk) for chunk in chunks]
    df = Counter(word for counter in counts for word in counter)
    vocabulary, idf, basis, vectors = _semantic_model(counts, df)
    metadata = {
        "version": _INDEX_VERSION,
        "generation": generation,
        "vocabulary": vocabulary,
        "chunks": [asdict(chunk) for chunk in chunks],
    }
    data = io.BytesIO()
    np.savez_compressed(
        data,
        metadata=np.frombuffer(json.dumps(metadata, ensure_ascii=False).encode(), dtype=np.uint8),
        idf=idf,
        basis=basis,
        vectors=vectors,
    )
    _atomic_write(root / _INDEX_NAME, data.getvalue())
    return {
        "publications": len(manifest["documents"]),
        "chunks": len(chunks),
        "dimensions": basis.shape[0],
        "index": _INDEX_NAME,
    }


def open_index(root: Path) -> RetrievalIndex:
    generation = snapshot_digest(load_manifest(root))
    path = root / _INDEX_NAME
    try:
        with np.load(path, allow_pickle=False) as stored:
            metadata = json.loads(stored["metadata"].tobytes())
            if metadata["version"] != _INDEX_VERSION or metadata["generation"] != generation:
                raise CorpusError("retrieval index is stale; run corpus index")
            chunks = [
                Chunk(**{**entry, "hierarchy": tuple(entry["hierarchy"])})
                for entry in metadata["chunks"]
            ]
            return RetrievalIndex(
                chunks,
                metadata["vocabulary"],
                stored["idf"],
                stored["basis"],
                stored["vectors"],
            )
    except FileNotFoundError as exc:
        raise CorpusError("no retrieval index; run corpus index") from exc
    except CorpusError:
        raise
    except (BadZipFile, EOFError, KeyError, OSError, TypeError, ValueError) as exc:
        raise CorpusError("could not read the retrieval index; run corpus index") from exc
