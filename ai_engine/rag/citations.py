"""Citation validation and groundedness scoring.

The generator may only reference opaque source ids (S1..Sn). This module:
* drops citations to ids that were not provided (counted as invalid),
* verifies each quoted excerpt actually occurs in the cited source (fuzzy, whitespace- and
  punctuation-insensitive),
* scores whether each statement is supported by its cited sources (lexical + semantic),
* computes an answer-level groundedness score = supported statements / statements.
"""
from __future__ import annotations

import difflib
import re

import numpy as np

from ai_engine.embeddings.embedder import get_embedder
from ai_engine.retrieval.bm25 import tokenize

SUPPORT_THRESHOLD = 0.5


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def quote_in_source(quote: str, source: str) -> tuple[bool, float]:
    q, s = _norm(quote), _norm(source)
    if not q:
        return False, 0.0
    if q in s:
        return True, 1.0
    # Fuzzy: best matching window of equal length.
    sm = difflib.SequenceMatcher(a=s, b=q, autojunk=False)
    m = sm.find_longest_match(0, len(s), 0, len(q))
    ratio = m.size / len(q)
    return ratio >= 0.85, round(ratio, 3)


def validate(key_points: list[dict], sources: dict[str, str]) -> dict:
    emb = get_embedder()
    invalid_ids: list[str] = []
    checked = []
    statements = [kp.get("statement", "") for kp in key_points]
    stmt_vecs = emb.encode(statements) if (emb and statements) else None
    src_ids = list(sources)
    src_vecs = dict(zip(src_ids, emb.encode([sources[s][:2000] for s in src_ids]))) if (emb and src_ids) else {}
    for idx, kp in enumerate(key_points):
        ids = [i.strip() for i in kp.get("source_ids", []) if isinstance(i, str)]
        valid = [i for i in ids if i in sources]
        invalid_ids.extend(i for i in ids if i not in sources)
        quote = kp.get("quote", "") or ""
        quote_ok, quote_score = False, 0.0
        for sid in valid:
            ok, sc = quote_in_source(quote, sources[sid])
            if sc > quote_score:
                quote_ok, quote_score = ok, sc
        support = 0.0
        for sid in valid:
            st = set(tokenize(kp.get("statement", "")))
            lexical = len(st & set(tokenize(sources[sid]))) / (len(st) or 1)
            semantic = float(stmt_vecs[idx] @ src_vecs[sid]) if stmt_vecs is not None else None
            s = lexical if semantic is None else 0.4 * lexical + 0.6 * float(np.clip((semantic - 0.3) / 0.5, 0, 1))
            support = max(support, s)
        if quote_ok:
            support = max(support, 0.75)
        status = "supported" if (valid and support >= SUPPORT_THRESHOLD) else ("weak" if valid else "uncited")
        checked.append({**kp, "source_ids": valid, "quote_verified": quote_ok, "quote_match": quote_score,
                        "support_score": round(support, 3), "support_status": status})
    n = len(checked) or 1
    supported = sum(1 for c in checked if c["support_status"] == "supported")
    return {
        "key_points": checked,
        "groundedness": round(supported / n, 3) if checked else 0.0,
        "quote_verification_rate": round(sum(1 for c in checked if c["quote_verified"]) / n, 3) if checked else 0.0,
        "invalid_citation_ids": sorted(set(invalid_ids)),
        "citation_validity": round(1 - len(invalid_ids) / max(1, sum(len(k.get("source_ids", [])) for k in key_points)), 3),
    }
