"""Hybrid retrieval: BM25 + dense vectors, reciprocal-rank fusion, metadata filters, reranking.

The index is built from :class:`Chunk` records (typically loaded from the database). It is
held in memory: for a corpus of ~10^4 clauses exact cosine search over a NumPy matrix takes
a few milliseconds and avoids a separate vector service. The backend can swap in pgvector
via the same :class:`VectorBackend` protocol.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from ai_engine.config import settings
from ai_engine.embeddings.embedder import get_embedder
from ai_engine.retrieval.bm25 import BM25Index, tokenize

log = logging.getLogger(__name__)


@dataclass
class Chunk:
    id: int
    text: str
    regulation_id: int
    regulation_title: str
    citation: str
    clause_ref: str
    authority: str
    jurisdiction: str
    category: str
    source_url: str
    version_label: str = ""
    publication_date: str | None = None
    effective_date: str | None = None
    verification_status: str = "verified_official_source"
    heading: str = ""
    topics: list[str] = field(default_factory=list)


@dataclass
class RetrievalResult:
    chunk: Chunk
    score: float
    bm25: float = 0.0
    dense: float = 0.0
    rerank: float | None = None
    rank_sources: dict = field(default_factory=dict)


@dataclass
class Filters:
    jurisdictions: list[str] | None = None
    authorities: list[str] | None = None
    categories: list[str] | None = None
    regulation_ids: list[int] | None = None

    def mask(self, chunks: list[Chunk]) -> np.ndarray:
        m = np.ones(len(chunks), dtype=bool)
        for i, c in enumerate(chunks):
            if self.jurisdictions and c.jurisdiction not in self.jurisdictions:
                m[i] = False
            elif self.authorities and c.authority not in self.authorities:
                m[i] = False
            elif self.categories and c.category not in self.categories and not (set(c.topics) & set(self.categories)):
                m[i] = False
            elif self.regulation_ids and c.regulation_id not in self.regulation_ids:
                m[i] = False
        return m


class VectorBackend(Protocol):
    def search(self, qvec: np.ndarray, mask: np.ndarray, k: int) -> list[tuple[int, float]]: ...


class NumpyVectorBackend:
    def __init__(self, matrix: np.ndarray):
        self.matrix = matrix

    def search(self, qvec: np.ndarray, mask: np.ndarray, k: int) -> list[tuple[int, float]]:
        sims = self.matrix @ qvec
        sims = np.where(mask, sims, -np.inf)
        k = min(k, int(mask.sum()))
        if k <= 0:
            return []
        idx = np.argpartition(-sims, k - 1)[:k]
        idx = idx[np.argsort(-sims[idx])]
        return [(int(i), float(sims[i])) for i in idx]


# Query understanding: map mentions to metadata filters / boosts.
AUTHORITY_ALIASES = {
    "RBI": [r"\brbi\b", r"reserve bank"], "SEBI": [r"\bsebi\b"], "IRDAI": [r"\birdai?\b"],
    "FINCEN": [r"\bfincen\b", r"financial crimes enforcement"], "SEC": [r"\bsec\b", r"securities and exchange commission"],
    "OCC": [r"\bocc\b", r"comptroller"], "FDIC": [r"\bfdic\b"], "FRB": [r"federal reserve", r"\bfed\b", r"\bfrb\b"],
    "CFPB": [r"\bcfpb\b", r"consumer financial protection"], "FINRA": [r"\bfinra\b"],
}
JURISDICTION_ALIASES = {"IN": [r"\bindia\b", r"\bindian\b"], "US": [r"\bunited states\b", r"\bu\.?s\.?\b", r"\busa\b", r"\bamerican\b"]}
AUTHORITY_JURISDICTION = {"RBI": "IN", "SEBI": "IN", "IRDAI": "IN", "FINCEN": "US", "SEC": "US", "OCC": "US",
                          "FDIC": "US", "FRB": "US", "CFPB": "US", "FINRA": "US"}


def analyse_query(q: str) -> dict:
    ql = q.lower()
    auths = [a for a, pats in AUTHORITY_ALIASES.items() if any(re.search(p, ql) for p in pats)]
    juris = [j for j, pats in JURISDICTION_ALIASES.items() if any(re.search(p, ql) for p in pats)]
    comparative = bool(re.search(r"\b(compare|comparison|versus|vs\.?|differ|difference|contrast)\b", ql)) and (len(auths) + len(juris) >= 2)
    cfr = re.findall(r"\d{1,2}\s*cfr\s*(?:part\s*)?[\d.()a-z-]+", ql)
    return {"authorities": auths, "jurisdictions": juris, "comparative": comparative, "citations": cfr}


class HybridRetriever:
    """Thread-safe, rebuildable hybrid index."""

    def __init__(self):
        self._lock = threading.RLock()
        self.chunks: list[Chunk] = []
        self.bm25 = BM25Index()
        self.vectors: VectorBackend | None = None
        self.dense_model: str | None = None
        self.built_at: float | None = None
        self._reranker = None
        self._reranker_failed: str | None = None

    # -- build -----------------------------------------------------------
    def build(self, chunks: list[Chunk], embeddings: np.ndarray | None = None, vector_backend: VectorBackend | None = None):
        with self._lock:
            t0 = time.time()
            self.chunks = chunks
            self.bm25 = BM25Index().fit([self._index_text(c) for c in chunks])
            if vector_backend is not None:
                self.vectors = vector_backend
            elif embeddings is not None and len(embeddings) == len(chunks):
                self.vectors = NumpyVectorBackend(embeddings.astype(np.float32))
            else:
                emb = get_embedder()
                if emb is not None and chunks:
                    self.vectors = NumpyVectorBackend(emb.encode([self._embed_text(c) for c in chunks]))
                else:
                    self.vectors = None
            emb = get_embedder()
            self.dense_model = emb.model_name if (emb and self.vectors is not None) else None
            self.built_at = time.time()
            log.info("Hybrid index built: %d chunks, dense=%s in %.1fs", len(chunks), bool(self.vectors), time.time() - t0)

    @staticmethod
    def _index_text(c: Chunk) -> str:
        return f"{c.regulation_title} {c.citation} {c.clause_ref} {c.heading} {c.text}"

    @staticmethod
    def _embed_text(c: Chunk) -> str:
        return f"{c.regulation_title}. {c.heading}. {c.text}"[:2000]

    # -- search ----------------------------------------------------------
    def search(self, query: str, k: int = 8, filters: Filters | None = None, mode: str = "hybrid",
               rerank: bool = True, candidates: int = 50) -> list[RetrievalResult]:
        with self._lock:
            if not self.chunks:
                return []
            filters = filters or Filters()
            mask = filters.mask(self.chunks)
            if not mask.any():
                return []
            qa = analyse_query(query)
            if qa["comparative"] and not (filters.authorities or filters.jurisdictions):
                return self._balanced_comparative(query, k, filters, qa, mode, rerank)
            fused = self._fuse(query, mask, mode, candidates)
            results = [RetrievalResult(self.chunks[i], s, b, d, rank_sources=rs) for i, s, b, d, rs in fused]
            self._apply_metadata_boost(results, qa)
            if rerank and mode != "bm25_only":
                results = self._rerank(query, results[: max(candidates // 2, k * 3)])
            return results[:k]

    def _fuse(self, query: str, mask: np.ndarray, mode: str, candidates: int):
        bm = self.bm25.scores(query)
        bm = np.where(mask, bm, 0)
        bm_rank = [i for i in np.argsort(-bm)[:candidates] if bm[i] > 0]
        dense_hits: list[tuple[int, float]] = []
        if mode in ("hybrid", "dense_only") and self.vectors is not None:
            emb = get_embedder()
            if emb is not None:
                q = emb.encode([query], is_query=True)[0]
                dense_hits = self.vectors.search(q, mask, candidates)
        if mode == "bm25_only" or not dense_hits:
            ranked = [(i, 1.0 / (60 + r + 1), float(bm[i]), 0.0, {"bm25_rank": r + 1}) for r, i in enumerate(bm_rank)]
            return ranked
        if mode == "dense_only":
            return [(i, s, float(bm[i]), s, {"dense_rank": r + 1}) for r, (i, s) in enumerate(dense_hits)]
        # Reciprocal rank fusion (k=60), robust to score-scale differences.
        scores: dict[int, float] = {}
        sources: dict[int, dict] = {}
        dense_score = {i: s for i, s in dense_hits}
        for r, i in enumerate(bm_rank):
            scores[i] = scores.get(i, 0) + 1.0 / (60 + r + 1)
            sources.setdefault(i, {})["bm25_rank"] = r + 1
        for r, (i, _) in enumerate(dense_hits):
            scores[i] = scores.get(i, 0) + 1.0 / (60 + r + 1)
            sources.setdefault(i, {})["dense_rank"] = r + 1
        ordered = sorted(scores.items(), key=lambda x: -x[1])
        return [(i, s, float(bm[i]), float(dense_score.get(i, 0.0)), sources[i]) for i, s in ordered]

    def _apply_metadata_boost(self, results: list[RetrievalResult], qa: dict):
        if not (qa["authorities"] or qa["jurisdictions"] or qa["citations"]):
            return
        for r in results:
            if r.chunk.authority in qa["authorities"]:
                r.score *= 1.25
            elif r.chunk.jurisdiction in qa["jurisdictions"]:
                r.score *= 1.1
            for c in qa["citations"]:
                if re.sub(r"\s+", "", c) in re.sub(r"\s+", "", r.chunk.citation.lower()):
                    r.score *= 1.5
        results.sort(key=lambda r: -r.score)

    def _balanced_comparative(self, query, k, filters, qa, mode, rerank):
        """For 'compare X and Y' questions retrieve evidence for each side separately."""
        groups = [("authority", a) for a in qa["authorities"]] or [("jurisdiction", j) for j in qa["jurisdictions"]]
        per = max(2, k // len(groups))
        per_group: list[list[RetrievalResult]] = []
        for kind, val in groups:
            f = Filters(jurisdictions=filters.jurisdictions, authorities=[val] if kind == "authority" else None,
                        categories=filters.categories, regulation_ids=filters.regulation_ids)
            if kind == "jurisdiction":
                f.jurisdictions = [val]
            stripped = query
            for a, pats in AUTHORITY_ALIASES.items():
                if a != val:
                    for p in pats:
                        stripped = re.sub(p, " ", stripped, flags=re.I)
            per_group.append(self.search(stripped, k=per, filters=f, mode=mode, rerank=rerank))
        # Interleave so each side of the comparison is represented near the top.
        out: list[RetrievalResult] = []
        for i in range(max((len(g) for g in per_group), default=0)):
            out.extend(g[i] for g in per_group if i < len(g))
        return out

    # -- reranking -------------------------------------------------------
    def reranker_status(self) -> dict:
        self._get_reranker()
        if self._reranker is not None:
            return {"type": "cross-encoder", "model": settings.reranker_model}
        return {"type": "heuristic", "reason": self._reranker_failed or "disabled"}

    def _get_reranker(self):
        if self._reranker is None and self._reranker_failed is None:
            if not settings.enable_reranker:
                self._reranker_failed = "disabled by ENABLE_RERANKER"
            else:
                try:
                    from sentence_transformers import CrossEncoder

                    self._reranker = CrossEncoder(settings.reranker_model, device="cpu")
                except Exception as exc:
                    self._reranker_failed = f"{type(exc).__name__}: {exc}"
        return self._reranker

    def _rerank(self, query: str, results: list[RetrievalResult]) -> list[RetrievalResult]:
        if not results:
            return results
        ce = self._get_reranker()
        if ce is not None:
            raw = ce.predict([(query, f"{r.chunk.regulation_title}. {r.chunk.text}"[:1500]) for r in results])
            raw = np.asarray(raw, dtype=np.float32)
            probs = 1 / (1 + np.exp(-raw))
            fused_max = max(r.score for r in results) or 1
            for r, p in zip(results, probs):
                r.rerank = float(p)
                # Blend: cross-encoder dominates, fusion score breaks ties / guards against CE misses.
                r.score = 0.8 * float(p) + 0.2 * (r.score / fused_max)
        else:
            qt = set(tokenize(query))
            fused_max = max(r.score for r in results) or 1
            for r in results:
                ct = set(tokenize(r.chunk.text))
                coverage = len(qt & ct) / (len(qt) or 1)
                r.rerank = float(coverage)
                r.score = 0.6 * (r.score / fused_max) + 0.4 * coverage
        results.sort(key=lambda r: -r.score)
        return results


retriever = HybridRetriever()
