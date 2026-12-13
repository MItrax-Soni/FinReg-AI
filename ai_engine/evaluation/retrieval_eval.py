"""Retrieval and Copilot evaluation on the developer-annotated gold set.

Metrics (regulation-level relevance): Recall@k, MRR@10, nDCG@10 for BM25-only, dense-only,
hybrid (RRF) and hybrid + cross-encoder rerank. Copilot: citation validity (every cited source
was retrieved), expected-regulation citation rate, insufficient-evidence rate on unanswerable
questions, and validation groundedness.
"""
from __future__ import annotations

import json
import math
import time

from ai_engine.config import DATA_DIR

GOLD = DATA_DIR / "evaluation" / "retrieval_gold.json"


def _metrics(ranked: list[str], relevant: set[str]) -> dict:
    out = {}
    for k in (1, 3, 5, 10):
        out[f"recall@{k}"] = 1.0 if relevant & set(ranked[:k]) else 0.0
    rr = next((1 / (i + 1) for i, r in enumerate(ranked[:10]) if r in relevant), 0.0)
    dcg, seen = 0.0, set()
    for i, r in enumerate(ranked[:10]):
        if r in relevant and r not in seen:
            dcg += 1 / math.log2(i + 2)
            seen.add(r)
    idcg = sum(1 / math.log2(i + 2) for i in range(min(len(relevant), 10)))
    out["mrr@10"] = rr
    out["ndcg@10"] = dcg / idcg if idcg else 0.0
    return out


def evaluate_retrieval(retriever, key_by_reg_id: dict[int, str]) -> dict:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    configs = {"bm25_only": dict(mode="bm25_only", rerank=False), "dense_only": dict(mode="dense_only", rerank=False),
               "hybrid": dict(mode="hybrid", rerank=False), "hybrid_rerank": dict(mode="hybrid", rerank=True)}
    results = {}
    for name, kw in configs.items():
        agg: dict[str, float] = {}
        t0 = time.time()
        try:
            for item in gold["queries"]:
                hits = retriever.search(item["q"], k=10, **kw)
                ranked = [key_by_reg_id.get(h.chunk.regulation_id, "?") for h in hits]
                for m, v in _metrics(ranked, set(item["relevant"])).items():
                    agg[m] = agg.get(m, 0.0) + v
        except Exception as exc:  # e.g. dense retrieval unavailable
            results[name] = {"error": f"{type(exc).__name__}: {exc}"}
            continue
        n = len(gold["queries"])
        results[name] = {m: round(v / n, 4) for m, v in agg.items()} | {"latency_ms_per_query": round(1000 * (time.time() - t0) / n, 1)}
    return {"task": "retrieval", "n_queries": len(gold["queries"]), "relevance": "regulation-level", "results": results,
            "data_provenance": gold["data_provenance"],
            "caveat": "Small developer-annotated set (regulation-level relevance); indicative only."}


def evaluate_copilot(retriever, key_by_reg_id: dict[int, str], provider_name: str | None = None) -> dict:
    from ai_engine.rag.copilot import answer

    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    n = len(gold["queries"])
    valid, expected_cited, grounded, insufficient_on_answerable, modes = 0, 0, [], 0, {}
    for item in gold["queries"]:
        a = answer(item["q"], retriever, provider_name=provider_name)
        modes[a.mode] = modes.get(a.mode, 0) + 1
        retrieved = {r["source_id"] for r in a.retrieved}
        cited = {c["source_id"] for c in a.citations}
        valid += cited <= retrieved
        cited_keys = {key_by_reg_id.get(c.get("regulation_id")) for c in a.citations}
        expected_cited += bool(cited_keys & set(item["relevant"]))
        insufficient_on_answerable += a.insufficient_evidence
        if a.validation.get("groundedness") is not None:
            grounded.append(a.validation["groundedness"])
    unans = gold["unanswerable"]
    refused = 0
    for q in unans:
        refused += answer(q, retriever, provider_name=provider_name).insufficient_evidence
    return {
        "task": "copilot", "n_answerable": n, "n_unanswerable": len(unans), "modes": modes,
        "metrics": {"citation_validity": round(valid / n, 4), "expected_regulation_cited": round(expected_cited / n, 4),
                    "mean_groundedness": round(sum(grounded) / len(grounded), 4) if grounded else None,
                    "false_insufficient_rate": round(insufficient_on_answerable / n, 4),
                    "unanswerable_flagged_rate": round(refused / len(unans), 4)},
        "caveat": "Developer-annotated questions; 'expected_regulation_cited' checks the regulation, not answer correctness.",
    }
