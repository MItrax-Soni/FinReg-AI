"""Hybrid regulatory topic classification.

Three independent signals, combined with documented weights so every label is explainable:

1. **Keyword/taxonomy score** — transparent phrase matches from the curated taxonomy.
2. **Embedding similarity** — cosine similarity between the text and each topic description
   (zero-shot, sentence-transformers).
3. **Supervised model** — TF-IDF + logistic regression trained on clause text with
   *distant supervision*: each clause inherits the curator-assigned category of its parent
   regulation. Evaluated with grouped cross-validation (grouped by regulation, so the model
   is never tested on clauses from a regulation it saw in training).

Signals that are unavailable (no trained model, no embedder) are omitted and the weights
re-normalised; the output lists which signals contributed.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ai_engine.classification.taxonomy import load_taxonomy
from ai_engine.config import MODELS_DIR
from ai_engine.embeddings.embedder import get_embedder

log = logging.getLogger(__name__)

WEIGHTS = {"keyword": 0.4, "embedding": 0.3, "supervised": 0.3}
MODEL_PATH = MODELS_DIR / "topic_classifier.joblib"


@dataclass
class TopicScore:
    code: str
    label: str
    score: float
    signals: dict[str, float]
    matched_keywords: list[str]


def keyword_scores(text: str) -> tuple[dict[str, float], dict[str, list[str]]]:
    tax = load_taxonomy()
    raw, hits = {}, {}
    for code, topic in tax.topics.items():
        matched = []
        s = 0.0
        for kw, pat in topic.keyword_patterns:
            n = len(pat.findall(text))
            if n:
                matched.append(kw)
                # Multi-word phrases are stronger evidence than single tokens; repeated hits saturate.
                s += (1.0 + 0.5 * (len(kw.split()) - 1)) * (1 + math.log(n))
        raw[code], hits[code] = s, matched
    # Squash to 0..1 so scores are comparable to cosine/probabilities.
    return {c: 1 - math.exp(-v / 3.0) for c, v in raw.items()}, hits


_topic_matrix_cache: tuple[list[str], np.ndarray] | None = None


def embedding_scores(texts: list[str]) -> list[dict[str, float]] | None:
    global _topic_matrix_cache
    emb = get_embedder()
    if emb is None:
        return None
    tax = load_taxonomy()
    if _topic_matrix_cache is None:
        codes = list(tax.topics)
        descs = [f"{tax.topics[c].label}. {tax.topics[c].description}" for c in codes]
        _topic_matrix_cache = (codes, emb.encode(descs, is_query=True))
    codes, tm = _topic_matrix_cache
    sims = emb.encode([t[:2000] for t in texts]) @ tm.T
    out = []
    for row in sims:
        # Rescale typical cosine range for bge (≈0.3–0.8) to 0..1.
        out.append({c: float(np.clip((s - 0.35) / 0.4, 0, 1)) for c, s in zip(codes, row)})
    return out


class SupervisedTopicModel:
    def __init__(self, pipeline, classes: list[str], meta: dict):
        self.pipeline, self.classes, self.meta = pipeline, classes, meta

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> "SupervisedTopicModel | None":
        if not path.exists():
            return None
        try:
            import joblib

            obj = joblib.load(path)
            return cls(obj["pipeline"], obj["classes"], obj.get("meta", {}))
        except Exception as exc:
            log.warning("Could not load topic model: %s", exc)
            return None

    def predict_proba(self, texts: list[str]) -> list[dict[str, float]]:
        probs = self.pipeline.predict_proba(texts)
        return [{c: float(p) for c, p in zip(self.pipeline.classes_, row)} for row in probs]


_supervised: SupervisedTopicModel | None | bool = False


def get_supervised() -> SupervisedTopicModel | None:
    global _supervised
    if _supervised is False:
        _supervised = SupervisedTopicModel.load()
    return _supervised  # type: ignore[return-value]


def reset_supervised_cache():
    global _supervised
    _supervised = False


def classify_batch(texts: list[str], top_k: int = 3, use_embeddings: bool = True) -> list[list[TopicScore]]:
    tax = load_taxonomy()
    emb_all = embedding_scores(texts) if use_embeddings else None
    sup = get_supervised()
    sup_all = sup.predict_proba(texts) if sup else None
    results = []
    for i, text in enumerate(texts):
        kw, hits = keyword_scores(text)
        signals = {"keyword": kw}
        if emb_all is not None:
            signals["embedding"] = emb_all[i]
        if sup_all is not None:
            signals["supervised"] = sup_all[i]
        wsum = sum(WEIGHTS[k] for k in signals)
        scored = []
        for code, topic in tax.topics.items():
            per = {k: round(v.get(code, 0.0), 4) for k, v in signals.items()}
            total = sum(WEIGHTS[k] * per[k] for k in per) / wsum
            scored.append(TopicScore(code, topic.label, round(total, 4), per, hits.get(code, [])))
        scored.sort(key=lambda s: s.score, reverse=True)
        results.append([s for s in scored[:top_k] if s.score > 0.05])
    return results


def classify(text: str, top_k: int = 3) -> list[TopicScore]:
    return classify_batch([text], top_k=top_k)[0]


def signals_available() -> list[str]:
    out = ["keyword"]
    if get_embedder() is not None:
        out.append("embedding")
    if get_supervised() is not None:
        out.append("supervised")
    return out
