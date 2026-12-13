"""AI Regulation Copilot — retrieval-augmented, citation-grounded answering.

Pipeline:  query rewrite (follow-ups) → hybrid retrieval + rerank → evidence sufficiency gate
→ injection scan → generation (LLM provider, or extractive mode) → citation validation →
confidence scoring → structured answer with full source metadata.

Citation metadata (authority, regulation, clause, URL, dates, verification status) is attached
by the server from the retrieval index — never taken from model output — so a model cannot
fabricate a citation; it can only point at the sources it was shown.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass, field

from ai_engine.classification.taxonomy import load_taxonomy
from ai_engine.compliance_matching.obligations import required_elements
from ai_engine.preprocessing.segment import split_sentences
from ai_engine.rag import citations as citation_validator
from ai_engine.rag.providers import LLMError, LLMRefusal, get_provider
from ai_engine.rag.safety import ANSWER_SCHEMA, SYSTEM_PROMPT, escape_for_block, scan_and_neutralise
from ai_engine.retrieval.bm25 import tokenize
from ai_engine.retrieval.hybrid import Filters, HybridRetriever, RetrievalResult

log = logging.getLogger(__name__)

DISCLAIMER = ("FinReg AI provides decision support for regulatory research. This answer is generated from "
              "retrieved regulatory text and is not legal advice, a regulator's interpretation, or a "
              "certification of compliance. Verify against the linked official source before relying on it.")

MIN_RERANK_PROB = 0.02    # cross-encoder probability below which evidence is treated as irrelevant
MIN_LEXICAL_COVERAGE = 0.25

_FOLLOWUP = re.compile(r"^\s*(and|what about|how about|also|then|so|does (it|that|this)|is (it|that|this)|"
                       r"what if|why|can you|explain|elaborate|more)\b|\b(it|they|them|this|that|these|those|its|their)\b", re.I)


@dataclass
class CopilotAnswer:
    question: str
    retrieval_query: str
    answer: str
    key_points: list[dict]
    interpretation: str
    practical_implications: list[str]
    follow_up_questions: list[str]
    insufficient_evidence: bool
    insufficiency_reason: str
    citations: list[dict]
    retrieved: list[dict]
    confidence: dict
    validation: dict
    provider: str
    model: str
    mode: str
    injection_flags: list[dict] = field(default_factory=list)
    disclaimer: str = DISCLAIMER
    latency_ms: int = 0
    usage: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)


def rewrite_query(question: str, history: list[dict]) -> str:
    """Make follow-up questions self-contained for retrieval by adding the previous question."""
    prev_user = [h["content"] for h in history if h.get("role") == "user"]
    if prev_user and (len(question.split()) <= 12 or _FOLLOWUP.search(question)):
        return f"{prev_user[-1]} {question}"
    return question


def _source_meta(sid: str, r: RetrievalResult) -> dict:
    c = r.chunk
    return {
        "source_id": sid, "chunk_id": c.id, "regulation_id": c.regulation_id, "authority": c.authority,
        "jurisdiction": c.jurisdiction, "regulation": c.regulation_title, "citation": c.citation,
        "clause": c.clause_ref, "heading": c.heading, "url": c.source_url, "version": c.version_label,
        "publication_date": c.publication_date, "effective_date": c.effective_date,
        "verification_status": c.verification_status, "excerpt": c.text[:700],
        "scores": {"final": round(r.score, 4), "bm25": round(r.bm25, 3), "dense": round(r.dense, 3),
                   "rerank": round(r.rerank, 4) if r.rerank is not None else None, **r.rank_sources},
    }


def _evidence_strength(results: list[RetrievalResult], question: str) -> tuple[bool, str, float]:
    if not results:
        return False, "No regulatory text in the index matched the question.", 0.0
    top = results[0]
    qt = set(tokenize(question))
    cov = max(len(qt & set(tokenize(r.chunk.text + " " + r.chunk.regulation_title))) / (len(qt) or 1) for r in results[:5])
    if top.rerank is not None and top.rerank < MIN_RERANK_PROB and cov < 0.5:
        return False, "Retrieved passages are not relevant enough to the question (low reranker relevance).", cov
    if cov < MIN_LEXICAL_COVERAGE:
        return False, "Retrieved passages share too few key terms with the question.", cov
    return True, "", cov


def answer(question: str, retriever: HybridRetriever, history: list[dict] | None = None,
           filters: Filters | None = None, k: int = 8, provider_name: str | None = None) -> CopilotAnswer:
    t0 = time.time()
    history = history or []
    rq = rewrite_query(question, history)
    results = retriever.search(rq, k=k, filters=filters)
    provider = get_provider(provider_name)
    sources, meta, flags = {}, [], []
    for i, r in enumerate(results, 1):
        sid = f"S{i}"
        scan = scan_and_neutralise(r.chunk.text)
        if scan.flagged:
            flags.append({"source_id": sid, "chunk_id": r.chunk.id, "flags": scan.flags})
        sources[sid] = scan.text
        meta.append(_source_meta(sid, r))
    q_scan = scan_and_neutralise(question)
    if q_scan.flagged:
        flags.append({"source_id": "user_question", "flags": q_scan.flags})
    sufficient, reason, coverage = _evidence_strength(results, rq)
    mode = "generative" if provider.generative else "extractive"
    usage: dict = {}
    model = provider.model

    if not sufficient:
        data = {"answer": "I could not find sufficient evidence in the indexed regulatory corpus to answer this question.",
                "key_points": [], "interpretation": "", "practical_implications": [], "evidence_sufficient": False,
                "insufficiency_reason": reason, "follow_up_questions": _suggest_followups(question, results)}
        mode = "insufficient_evidence"
    elif provider.generative:
        try:
            res = provider.generate_json(SYSTEM_PROMPT, _build_user_prompt(question, history, sources, meta), ANSWER_SCHEMA)
            data, usage, model = res.data, res.usage, res.model
        except (LLMError, LLMRefusal) as exc:
            log.warning("LLM generation failed (%s); falling back to extractive answer", exc)
            data = _extractive(question, rq, results, sources)
            data["generation_error"] = str(exc)
            mode = "extractive_fallback"
    else:
        data = _extractive(question, rq, results, sources)

    validation = citation_validator.validate(data.get("key_points", []), sources)
    used_ids = sorted({sid for kp in validation["key_points"] for sid in kp["source_ids"]}, key=lambda s: int(s[1:]))
    citations = [m for m in meta if m["source_id"] in used_ids]
    insufficient = not data.get("evidence_sufficient", True) or not sufficient
    conf = _confidence(results, validation, citations, insufficient, coverage)
    return CopilotAnswer(
        question=question, retrieval_query=rq, answer=data.get("answer", ""), key_points=validation["key_points"],
        interpretation=data.get("interpretation", ""), practical_implications=data.get("practical_implications", []),
        follow_up_questions=data.get("follow_up_questions", [])[:4], insufficient_evidence=insufficient,
        insufficiency_reason=data.get("insufficiency_reason", "") or reason, citations=citations, retrieved=meta,
        confidence=conf, validation={k: v for k, v in validation.items() if k != "key_points"} | (
            {"generation_error": data["generation_error"]} if "generation_error" in data else {}),
        provider=provider.name if mode != "extractive_fallback" else f"{provider.name}→extractive", model=model,
        mode=mode, injection_flags=flags, latency_ms=int((time.time() - t0) * 1000), usage=usage,
    )


def _build_user_prompt(question: str, history: list[dict], sources: dict[str, str], meta: list[dict]) -> str:
    blocks = []
    for m in meta:
        sid = m["source_id"]
        attrs = (f'id="{sid}" authority="{m["authority"]}" jurisdiction="{m["jurisdiction"]}" '
                 f'citation="{escape_for_block(m["citation"])}" clause="{escape_for_block(m["clause"])}" '
                 f'regulation="{escape_for_block(m["regulation"])[:150]}"')
        blocks.append(f"<source {attrs}>\n{escape_for_block(sources[sid])}\n</source>")
    convo = ""
    if history:
        turns = [f"{h['role']}: {h['content'][:600]}" for h in history[-6:]]
        convo = "<conversation_so_far>\n" + "\n".join(turns) + "\n</conversation_so_far>\n\n"
    return (f"<sources>\n" + "\n\n".join(blocks) + "\n</sources>\n\n" + convo +
            f"<question>\n{escape_for_block(question)}\n</question>\n\n"
            "Answer using only the sources. Cite source ids for every key point and quote verbatim.")


def _extractive(question: str, rq: str, results: list[RetrievalResult], sources: dict[str, str]) -> dict:
    """Deterministic answer assembled from verbatim sentences of the top sources (no LLM)."""
    qt = set(tokenize(rq))
    picked = []
    for i, r in enumerate(results[:5], 1):
        sid = f"S{i}"
        best, best_s = None, 0.0
        for sent in split_sentences(sources[sid]):
            st = set(tokenize(sent))
            if len(st) < 4:
                continue
            s = len(qt & st) / (len(st) ** 0.5)
            if s > best_s:
                best, best_s = sent, s
        if best and best_s > 0:
            picked.append((sid, r, best))
    key_points = []
    for sid, r, sent in picked[:4]:
        c = r.chunk
        key_points.append({"statement": f"{c.authority} — {c.citation} {c.clause_ref}: {sent[:400]}",
                           "source_ids": [sid], "quote": sent[:300]})
    tax = load_taxonomy()
    topics = list(dict.fromkeys(t for _, r, _ in picked for t in (r.chunk.topics or [r.chunk.category])))
    els = required_elements(" ".join(s for _, _, s in picked), topics)
    implications = [f"Review documented controls for: {e['label']} ({tax.topics[e['topic']].label})." for e in els[:5]]
    auths = sorted({r.chunk.authority for _, r, _ in picked})
    return {
        "answer": (f"The most relevant provisions retrieved are from {', '.join(auths)}. The key requirements, quoted "
                   f"verbatim from the sources, are listed below." if picked else "No directly relevant sentence was found."),
        "key_points": key_points,
        "interpretation": ("Extractive mode: no generative model is configured, so no AI interpretation is provided. "
                           "Key points are verbatim excerpts ranked by relevance; implications below are derived "
                           "from FinReg AI's control taxonomy rules, not from an LLM."),
        "practical_implications": implications,
        "evidence_sufficient": bool(picked), "insufficiency_reason": "" if picked else "No relevant sentences found",
        "follow_up_questions": _suggest_followups(question, results),
    }


def _suggest_followups(question: str, results: list[RetrievalResult]) -> list[str]:
    out = []
    for r in results[:3]:
        c = r.chunk
        out.append(f"What does {c.citation} {c.clause_ref} require?")
    if results:
        out.append(f"What evidence would an auditor expect for {results[0].chunk.regulation_title[:80]}?")
    return list(dict.fromkeys(out))[:4]


def _confidence(results, validation, citations, insufficient, coverage) -> dict:
    if insufficient:
        return {"level": "Low", "score": 0.1, "reasons": ["Insufficient evidence retrieved"]}
    reasons = []
    top_rr = results[0].rerank if results and results[0].rerank is not None else None
    retrieval = top_rr if top_rr is not None else min(1.0, coverage)
    reasons.append(f"Top retrieval relevance {retrieval:.2f}")
    g = validation["groundedness"]
    reasons.append(f"{g:.0%} of key points supported by cited text")
    qv = validation["quote_verification_rate"]
    reasons.append(f"{qv:.0%} of quotes verified verbatim in sources")
    if validation["invalid_citation_ids"]:
        reasons.append(f"Invalid citation ids removed: {', '.join(validation['invalid_citation_ids'])}")
    verified = sum(1 for c in citations if c["verification_status"] == "verified_official_source")
    vr = verified / len(citations) if citations else 0
    reasons.append(f"{verified}/{len(citations)} cited sources verified official")
    score = 0.35 * min(1.0, retrieval * 1.2) + 0.35 * g + 0.15 * qv + 0.15 * vr
    if validation["invalid_citation_ids"]:
        score -= 0.15
    score = max(0.0, min(1.0, score))
    level = "High" if score >= 0.7 else ("Medium" if score >= 0.45 else "Low")
    return {"level": level, "score": round(score, 3), "reasons": reasons}
