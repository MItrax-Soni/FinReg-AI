"""Sentence embeddings with graceful degradation.

Default model: ``BAAI/bge-small-en-v1.5`` (384-d, strong retrieval quality for its size).
If sentence-transformers or the model weights are unavailable, :func:`get_embedder`
returns ``None`` and callers fall back to lexical-only retrieval — the system reports this
state rather than pretending dense retrieval is active.
"""
from __future__ import annotations

import logging
import threading

import numpy as np

from ai_engine.config import settings

log = logging.getLogger(__name__)

_lock = threading.Lock()
_instance: "Embedder | None" = None
_failed: str | None = None

# BGE models are trained with an instruction prefix for queries (not passages).
_QUERY_PREFIX = {"BAAI/bge-small-en-v1.5": "Represent this sentence for searching relevant passages: "}


class Embedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.model = SentenceTransformer(model_name, device="cpu")
        self.dim = int(getattr(self.model, "get_embedding_dimension", None) and self.model.get_embedding_dimension() or self.model.get_sentence_embedding_dimension())
        self.query_prefix = _QUERY_PREFIX.get(model_name, "")

    def encode(self, texts: list[str], *, is_query: bool = False, batch_size: int = 32) -> np.ndarray:
        if is_query and self.query_prefix:
            texts = [self.query_prefix + t for t in texts]
        vecs = self.model.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                                 show_progress_bar=False, convert_to_numpy=True)
        return vecs.astype(np.float32)


def get_embedder() -> Embedder | None:
    global _instance, _failed
    if not settings.enable_dense:
        return None
    if _instance is not None or _failed is not None:
        return _instance
    with _lock:
        if _instance is None and _failed is None:
            try:
                _instance = Embedder(settings.embedding_model)
            except Exception as exc:  # missing package / weights / offline
                _failed = f"{type(exc).__name__}: {exc}"
                log.warning("Dense embeddings unavailable, using lexical retrieval only: %s", _failed)
    return _instance


def embedder_status() -> dict:
    e = get_embedder()
    if e:
        return {"available": True, "model": e.model_name, "dim": e.dim}
    return {"available": False, "model": settings.embedding_model,
            "reason": "disabled by ENABLE_DENSE_RETRIEVAL" if not settings.enable_dense else _failed}


def cosine_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Cosine similarity for L2-normalised matrices."""
    return a @ b.T
