"""Builds the in-memory hybrid retrieval index from the database.

Embeddings are persisted on ``document_chunks`` so a restart only decodes stored vectors;
chunks without an embedding for the active model are embedded and written back.
On PostgreSQL with pgvector, vectors are also mirrored to ``chunk_vectors`` (see migration
0002) and searched there via :class:`PgVectorBackend`.
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ai_engine.embeddings.embedder import get_embedder
from ai_engine.retrieval.hybrid import Chunk, retriever
from app.core.database import SessionLocal
from app.models import DocumentChunk, RegulatoryClause, Regulation, RegulationVersion

log = logging.getLogger(__name__)
_state = {"status": "not_built", "chunks": 0, "built_at": None, "duration_s": None, "error": None, "vector_backend": None}
_build_lock = threading.Lock()


class PgVectorBackend:
    """Vector search delegated to PostgreSQL/pgvector (HNSW, cosine distance)."""

    def __init__(self, chunk_ids: list[int]):
        self.pos = {cid: i for i, cid in enumerate(chunk_ids)}

    def search(self, qvec: np.ndarray, mask: np.ndarray, k: int) -> list[tuple[int, float]]:
        with SessionLocal() as db:
            rows = db.execute(text("SELECT chunk_id, 1 - (embedding <=> CAST(:q AS vector)) AS sim FROM chunk_vectors "
                                   "ORDER BY embedding <=> CAST(:q AS vector) LIMIT :n"),
                              {"q": "[" + ",".join(f"{x:.6f}" for x in qvec) + "]", "n": max(k * 4, 100)}).all()
        out = []
        for cid, sim in rows:
            i = self.pos.get(cid)
            if i is not None and mask[i]:
                out.append((i, float(sim)))
            if len(out) >= k:
                break
        return out


def _pgvector_available(db: Session) -> bool:
    if db.bind.dialect.name != "postgresql":
        return False
    try:
        return bool(db.execute(text("SELECT to_regclass('public.chunk_vectors') IS NOT NULL")).scalar())
    except Exception:
        return False


def build_index(db: Session | None = None) -> dict:
    own = db is None
    db = db or SessionLocal()
    with _build_lock:
        t0 = time.time()
        _state["status"] = "building"
        try:
            rows = db.execute(
                select(DocumentChunk, RegulatoryClause, Regulation, RegulationVersion)
                .join(RegulatoryClause, DocumentChunk.clause_id == RegulatoryClause.id)
                .join(Regulation, DocumentChunk.regulation_id == Regulation.id)
                .join(RegulationVersion, DocumentChunk.version_id == RegulationVersion.id)
                .order_by(DocumentChunk.id)).all()
            emb = get_embedder()
            chunks, vecs, missing = [], [], []
            for ch, cl, reg, ver in rows:
                chunks.append(Chunk(
                    id=ch.id, text=ch.text, regulation_id=reg.id, regulation_title=reg.title, citation=reg.citation,
                    clause_ref=cl.clause_ref, authority=reg.authority.code, jurisdiction=reg.jurisdiction,
                    category=reg.category, source_url=ver.source_url, version_label=ver.version_label,
                    publication_date=reg.publication_date.isoformat() if reg.publication_date else None,
                    effective_date=reg.effective_date.isoformat() if reg.effective_date else None,
                    verification_status=reg.verification_status, heading=cl.heading, topics=cl.topics or []))
                if emb is not None:
                    if ch.embedding is not None and ch.embedding_model == emb.model_name:
                        vecs.append(np.frombuffer(ch.embedding, dtype=np.float32))
                    else:
                        vecs.append(None)
                        missing.append((len(chunks) - 1, ch))
            if emb is not None and missing:
                new = emb.encode([f"{chunks[i].regulation_title}. {chunks[i].heading}. {chunks[i].text}"[:2000] for i, _ in missing])
                for (i, ch), v in zip(missing, new):
                    vecs[i] = v
                    ch.embedding, ch.embedding_model = v.astype(np.float32).tobytes(), emb.model_name
                db.commit()
            matrix = np.vstack(vecs).astype(np.float32) if (emb is not None and vecs) else None
            backend = None
            if matrix is not None and _pgvector_available(db):
                _sync_pgvector(db, [c.id for c in chunks], matrix)
                backend = PgVectorBackend([c.id for c in chunks])
            retriever.build(chunks, embeddings=matrix, vector_backend=backend)
            _state.update(status="ready", chunks=len(chunks), built_at=time.time(), duration_s=round(time.time() - t0, 2),
                          error=None, vector_backend="pgvector" if backend else ("numpy" if matrix is not None else "none (lexical only)"))
        except Exception as exc:  # surfaced on the status endpoint
            log.exception("Index build failed")
            _state.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            if own:
                db.close()
    return dict(_state)


def _sync_pgvector(db: Session, ids: list[int], matrix: np.ndarray) -> None:
    have = {r[0] for r in db.execute(text("SELECT chunk_id FROM chunk_vectors")).all()}
    todo = [(cid, matrix[i]) for i, cid in enumerate(ids) if cid not in have]
    for cid, v in todo:
        db.execute(text("INSERT INTO chunk_vectors (chunk_id, embedding) VALUES (:c, CAST(:v AS vector)) ON CONFLICT DO NOTHING"),
                   {"c": cid, "v": "[" + ",".join(f"{x:.6f}" for x in v) + "]"})
    stale = have - set(ids)
    if stale:
        db.execute(text("DELETE FROM chunk_vectors WHERE chunk_id = ANY(:ids)"), {"ids": list(stale)})
    db.commit()


def build_in_background() -> None:
    threading.Thread(target=build_index, daemon=True, name="index-build").start()


def index_status() -> dict:
    return dict(_state)
