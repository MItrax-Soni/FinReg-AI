"""Compliance gap detection: obligations × policy sections.

Hybrid matching (all four signals are reported per mapping):
  * semantic similarity — sentence-transformer cosine between obligation and policy section
  * lexical overlap     — BM25-normalised term overlap
  * taxonomy alignment  — shared regulatory topics
  * element coverage    — each required control element checked by pattern and semantics

Status assignment is rule-based (documented in docs/COMPLIANCE_ENGINE.md). Results describe
*documentary coverage only* and are always created with reviewer_status = "pending": the
engine never declares an institution legally compliant.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from ai_engine.classification.taxonomy import load_taxonomy
from ai_engine.embeddings.embedder import get_embedder
from ai_engine.preprocessing.segment import split_sentences
from ai_engine.retrieval.bm25 import tokenize
from ai_engine.risk_models.scoring import score_finding

METHODOLOGY_VERSION = "gap-engine-1.3"

THRESHOLDS = {
    "candidate": 0.33,       # minimum combined score to treat a section as relevant evidence
    "strong": 0.55,          # strong correspondence
    # Sentence-level cosine (bge-small) for semantic element coverage. Raised from 0.60 after every
    # semantic hit in 0.60-0.68 on the synthetic demo set proved a false positive (see TESTING_REPORT).
    "element_semantic": 0.75,
}
WEIGHTS_DENSE = {"semantic": 0.55, "lexical": 0.25, "taxonomy": 0.20}
WEIGHTS_LEXICAL = {"lexical": 0.6, "taxonomy": 0.4}


@dataclass
class ObligationInput:
    id: int
    text: str
    topics: list[str]
    elements: list[dict]
    citation: str = ""
    clause_ref: str = ""


@dataclass
class SectionInput:
    id: int
    document_id: int
    ref: str
    title: str
    text: str
    topics: list[str] = field(default_factory=list)


@dataclass
class Mapping:
    section_id: int
    combined: float
    semantic: float | None
    lexical: float
    taxonomy: float


@dataclass
class FindingResult:
    obligation_id: int
    status: str
    mappings: list[Mapping]
    covered_elements: list[dict]
    missing_elements: list[dict]
    evidence: list[dict]
    rationale: list[str]
    risk: dict
    confidence: float
    best_score: float


def _lexical_matrix(obl_texts: list[str], sec_texts: list[str]) -> np.ndarray:
    ob = [set(tokenize(t)) for t in obl_texts]
    sc = [set(tokenize(t)) for t in sec_texts]
    m = np.zeros((len(ob), len(sc)), dtype=np.float32)
    for i, a in enumerate(ob):
        if not a:
            continue
        for j, b in enumerate(sc):
            if b:
                # Fraction of obligation terms present in the section (recall-oriented).
                m[i, j] = len(a & b) / len(a)
    return np.clip(m * 1.4, 0, 1)


def _taxonomy_matrix(obls: list[ObligationInput], secs: list[SectionInput]) -> np.ndarray:
    m = np.zeros((len(obls), len(secs)), dtype=np.float32)
    for i, o in enumerate(obls):
        ot = set(o.topics[:2])
        for j, s in enumerate(secs):
            st = set(s.topics[:3])
            if ot and st:
                m[i, j] = 1.0 if o.topics[0] in st else (0.5 if ot & st else 0.0)
    return m


def _rescale_cos(c: np.ndarray) -> np.ndarray:
    return np.clip((c - 0.40) / 0.40, 0, 1)


def assess(obligations: list[ObligationInput], sections: list[SectionInput], criticality_override: dict | None = None,
           risk_cfg: dict | None = None) -> list[FindingResult]:
    tax = load_taxonomy()
    if not obligations:
        return []
    if not sections:
        return [FindingResult(o.id, "Insufficient Evidence", [], [], o.elements, [], ["No policy documents were provided"],
                              score_finding("Insufficient Evidence", len(o.elements), _crit(o, tax, criticality_override), 0.0, risk_cfg).to_dict(),
                              0.9, 0.0) for o in obligations]
    emb = get_embedder()
    lex = _lexical_matrix([o.text for o in obligations], [f"{s.title} {s.text}" for s in sections])
    taxm = _taxonomy_matrix(obligations, sections)
    sem = None
    sent_index: list[tuple[int, str]] = []
    sent_vecs = None
    if emb is not None:
        ov = emb.encode([o.text for o in obligations], is_query=True)
        sv = emb.encode([f"{s.title}. {s.text}"[:2000] for s in sections])
        sem = _rescale_cos(ov @ sv.T)
        combined = WEIGHTS_DENSE["semantic"] * sem + WEIGHTS_DENSE["lexical"] * lex + WEIGHTS_DENSE["taxonomy"] * taxm
        for j, s in enumerate(sections):
            for sent in split_sentences(s.text):
                if len(sent) > 20:
                    sent_index.append((j, sent))
        if sent_index:
            sent_vecs = emb.encode([t for _, t in sent_index])
    else:
        combined = WEIGHTS_LEXICAL["lexical"] * lex + WEIGHTS_LEXICAL["taxonomy"] * taxm

    policy_topics = {t for s in sections for t in s.topics[:2]}
    element_label_vecs = {}
    if emb is not None:
        labels = sorted({e["label"] for o in obligations for e in o.elements})
        if labels:
            element_label_vecs = dict(zip(labels, emb.encode(labels, is_query=True)))

    results = []
    for i, o in enumerate(obligations):
        order = np.argsort(-combined[i])[:3]
        maps = [Mapping(sections[j].id, round(float(combined[i, j]), 4),
                        round(float(sem[i, j]), 4) if sem is not None else None,
                        round(float(lex[i, j]), 4), round(float(taxm[i, j]), 4)) for j in order]
        best = float(combined[i, order[0]])
        relevant = [j for j in order if combined[i, j] >= THRESHOLDS["candidate"]]
        rationale = [f"Best policy match score {best:.2f} (candidate threshold {THRESHOLDS['candidate']}, strong {THRESHOLDS['strong']})"]
        covered, missing, evidence = [], [], []
        for j in relevant:
            s = sections[j]
            evidence.append({"section_id": s.id, "document_id": s.document_id, "section_ref": s.ref, "section_title": s.title,
                             "excerpt": _best_excerpt(o.text, s.text), "score": round(float(combined[i, j]), 3)})
        rel_text = " ".join(sections[j].text for j in relevant)
        rel_sent_mask = None
        if sent_vecs is not None and relevant:
            rel_sent_mask = np.array([j in relevant for j, _ in sent_index])
        for el in o.elements:
            hit = _element_pattern_hit(el, rel_text, tax)
            how = "pattern" if hit else None
            if not hit and rel_sent_mask is not None and rel_sent_mask.any() and el["label"] in element_label_vecs:
                sims = sent_vecs[rel_sent_mask] @ element_label_vecs[el["label"]]
                k = int(np.argmax(sims))
                if sims[k] >= THRESHOLDS["element_semantic"]:
                    hit = [t for (j, t), m in zip(sent_index, rel_sent_mask) if m][k][:240]
                    how = f"semantic ({sims[k]:.2f})"
            if hit:
                covered.append({**el, "matched_by": how, "evidence": hit if isinstance(hit, str) else ", ".join(hit)[:240]})
            else:
                missing.append(el)
        primary = o.topics[0] if o.topics else None
        topic_label = tax.topics[primary].label if primary in tax.topics else "this topic"
        n_el = len(o.elements)
        if not relevant:
            if primary in policy_topics:
                status = "Non-Compliant"
                rationale.append(f"Submitted policies address {topic_label} but no provision corresponds to this obligation")
            else:
                status = "Insufficient Evidence"
                rationale.append(f"No submitted document addresses {topic_label}; cannot assess")
            missing = list(o.elements)
            covered = []
        elif n_el:
            cov = len(covered) / n_el
            rationale.append(f"Required elements covered: {len(covered)}/{n_el}")
            if cov == 1.0 and best >= THRESHOLDS["strong"]:
                status = "Compliant"
                rationale.append("All required elements documented with strong correspondence (documentary coverage only)")
            elif cov >= 0.5 or best >= THRESHOLDS["strong"]:
                status = "Partially Compliant"
                rationale.append("Some required elements are missing or correspondence is moderate")
            elif covered:
                status = "Partially Compliant"
                rationale.append("Fewer than half of the required elements are documented")
            else:
                status = "Non-Compliant"
                rationale.append("Related policy text exists but none of the required elements are documented")
        else:
            if best >= THRESHOLDS["strong"]:
                status = "Compliant"
                rationale.append("Strong correspondence; obligation has no taxonomy elements to check individually")
            else:
                status = "Partially Compliant"
                rationale.append("Only moderate correspondence with policy text")
        crit = _crit(o, tax, criticality_override)
        risk = score_finding(status, len(missing), crit, best, risk_cfg).to_dict()
        conf = _confidence(best, n_el, len(covered), status, emb is not None)
        results.append(FindingResult(o.id, status, maps, covered, missing, evidence, rationale, risk, conf, round(best, 4)))
    return results


def _crit(o: ObligationInput, tax, override) -> int:
    if not o.topics:
        return 3
    if override and o.topics[0] in override:
        return int(override[o.topics[0]])
    t = tax.topic(o.topics[0])
    return t.criticality if t else 3


def _element_pattern_hit(el: dict, text: str, tax) -> list[str] | None:
    topic = tax.topic(el.get("topic", ""))
    if not topic or not text:
        return None
    for e in topic.elements:
        if e.code == el["code"]:
            hits = e.matches(text)
            return hits or None
    return None


def _best_excerpt(query: str, text: str, max_len: int = 320) -> str:
    qt = set(tokenize(query))
    best, best_s = "", -1.0
    for s in split_sentences(text):
        st = set(tokenize(s))
        sc = len(qt & st) / (len(st) ** 0.5 or 1)
        if sc > best_s:
            best, best_s = s, sc
    return (best or text)[:max_len]


def _confidence(best: float, n_el: int, n_cov: int, status: str, dense: bool) -> float:
    """How decisive the evidence is for the assigned status (not the probability of compliance)."""
    if status in ("Insufficient Evidence", "Non-Compliant") and best < 0.2:
        c = 0.8
    elif status == "Compliant":
        c = 0.5 + 0.4 * min(1.0, (best - 0.55) / 0.3 + 0.3)
    else:
        margin = abs(best - THRESHOLDS["candidate"])
        c = 0.45 + min(0.35, margin)
        if n_el:
            c += 0.1 * (1 - abs(0.5 - n_cov / n_el))
    if not dense:
        c -= 0.1
    return round(max(0.2, min(0.95, c)), 2)


def sentence_overlap(a: str, b: str) -> float:
    ta, tb = set(tokenize(a)), set(tokenize(b))
    return len(ta & tb) / (len(ta) or 1)


def normalise_ws(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()
