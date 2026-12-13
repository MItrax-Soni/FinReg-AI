"""Obligation extraction from regulatory clauses.

An *obligation* is a clause that imposes a duty or prohibition. Extraction is rule-based
and explainable: mandatory modal verbs ("shall", "must", "is required to") mark candidate
sentences; definitional/commencement sentences are excluded; the subject (who) and the
action (what) are split at the modal; deadlines/frequencies come from the NER module; and
required *control elements* are attached from the taxonomy so gap detection can later check
each element individually.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ai_engine.classification.taxonomy import load_taxonomy
from ai_engine.preprocessing.ner import extract_entities
from ai_engine.preprocessing.segment import split_sentences

_MANDATORY = re.compile(r"\b(shall not|must not|may not|shall|must|is required to|are required to|is obligated to)\b", re.I)
_EXCLUDE = re.compile(
    r"\b(shall|must) (mean|have the (same )?meaning|be called|be construed|include[s]? |come into (force|effect)|not apply|be deemed|be applicable to)\b"
    r"|\bmeans\b.{0,40}$|\bhereinafter\b|\bas (defined|used) in\b", re.I)
_FREQ = re.compile(r"\b(annually|annual|yearly|semi-annual|half-yearly|quarterly|monthly|weekly|daily|periodic(?:al)?ly|on an ongoing basis|ongoing|once (?:in|every) (?:\w+ )?(?:years?|months?)|every (?:\w+ )?(?:years?|months?|days?))\b", re.I)

FREQ_NORMALISE = [
    (r"daily", "daily"), (r"weekly", "weekly"), (r"monthly", "monthly"), (r"quarterly", "quarterly"),
    (r"semi-annual|half-yearly", "semi-annual"), (r"annual|yearly", "annual"),
    (r"once (in|every) (two|2) years|every (two|2) years", "every 2 years"),
    (r"(eight|8) years", "every 8 years"), (r"(ten|10) years", "every 10 years"),
    (r"ongoing|periodic", "ongoing"),
]


@dataclass
class ObligationCandidate:
    clause_ref: str
    text: str
    modality: str  # mandatory | prohibition
    subject: str
    action: str
    frequency: str | None
    deadlines: list[str]
    thresholds: list[str]
    elements: list[dict] = field(default_factory=list)  # [{code,label,topic}]
    confidence: float = 0.0
    sentences: list[str] = field(default_factory=list)


def normalise_frequency(text: str) -> str | None:
    m = _FREQ.search(text)
    if not m:
        return None
    raw = m.group(0).lower()
    for pat, label in FREQ_NORMALISE:
        if re.search(pat, raw):
            return label
    return raw


def required_elements(text: str, topics: list[str]) -> list[dict]:
    tax = load_taxonomy()
    out, seen = [], set()
    for idx, t in enumerate(topics):
        topic = tax.topic(t)
        if not topic:
            continue
        # Secondary topics only contribute elements when the clause itself carries that topic's
        # vocabulary (avoids e.g. "futures contracts" in a records rule pulling in outsourcing
        # "contract terms").
        if idx > 0 and not any(pat.search(text) for _, pat in topic.keyword_patterns):
            continue
        for el in topic.elements:
            if el.code in seen:
                continue
            if el.matches(text):
                seen.add(el.code)
                out.append({"code": el.code, "label": el.label, "topic": t})
    return out


# A parent clause that introduces a list of required items ("must ... include, at a minimum:").
_LIST_STEM = re.compile(r"(?:include[sd]?|following|at a minimum|comprise[sd]?|consist[s]? of|namely)\s*[:—-]?\s*$|:\s*$", re.I)


def is_list_stem(text: str) -> bool:
    return bool(_LIST_STEM.search(text.strip()))


def has_mandatory(text: str) -> bool:
    return bool(_MANDATORY.search(text))


def parent_ref(ref: str) -> str | None:
    m = re.match(r"^(.+?)\s*\([^()]+\)$", ref.strip())
    return m.group(1) if m else None


def inheritance_context(ref: str, texts_by_ref: dict[str, str]) -> tuple[str, str] | None:
    """For a list item, return (stem_ref, modal_text) when its parent is a list stem whose
    duty-bearing text (the parent or an ancestor) contains a mandatory modal."""
    p = parent_ref(ref)
    if not p or p not in texts_by_ref or not is_list_stem(texts_by_ref[p]):
        return None
    q = p
    for _ in range(6):
        if has_mandatory(texts_by_ref[q]):
            return p, texts_by_ref[q]
        q = parent_ref(q)
        if not q or q not in texts_by_ref:
            return None
    return None


def extract_from_clause(clause_ref: str, text: str, heading: str = "", topics: list[str] | None = None,
                        inherited_from: tuple[str, str] | None = None) -> ObligationCandidate | None:
    """Return a clause-level obligation, or None if the clause imposes no duty.

    ``inherited_from`` = (parent_ref, parent_text) for list items under a mandatory stem such as
    "(a) Each bank shall ... include, at a minimum:" — the item carries the parent's duty even
    though it contains no modal verb itself.
    """
    if re.search(r"\bdefinitions?\b|\bshort title\b|\bpreamble\b|\bintroduction\b", heading or "", re.I):
        return None
    sents = [s for s in split_sentences(text) if _MANDATORY.search(s) and not _EXCLUDE.search(s)]
    inherited = False
    if not sents and inherited_from and len(text.strip()) > 25 and not is_list_stem(text):
        pm = _MANDATORY.search(inherited_from[1])
        if not pm:
            return None
        sents = [text.strip()]
        inherited = True
    if not sents:
        return None
    first = sents[0]
    if inherited:
        pm = _MANDATORY.search(inherited_from[1])
        modal = pm.group(1).lower()
        subject = re.sub(r"^\(?[\w.]{1,6}\)\s*|^\d+(\.\d+)*\.?\s*", "", inherited_from[1][: pm.start()]).strip(" ,;:—-")[-120:]
        action = re.sub(r"^\(?[\w.]{1,6}\)\s*", "", first)[:300]
    else:
        m = _MANDATORY.search(first)
        modal = m.group(1).lower()
        subject = re.sub(r"^\(?[\w.]{1,6}\)\s*|^\d+(\.\d+)*\.?\s*", "", first[: m.start()]).strip(" ,;:—-")[-120:]
        action = first[m.end():].strip()[:300]
    modality = "prohibition" if modal.endswith("not") else "mandatory"
    ents = extract_entities(" ".join(sents))
    deadlines = sorted({e.text for e in ents if e.label == "DURATION"})[:5]
    thresholds = sorted({e.text for e in ents if e.label in ("MONEY", "PERCENT")})[:5]
    elements = required_elements(" ".join(sents), topics or [])
    # Confidence: strong modal + identifiable subject + concrete action verb.
    conf = 0.5 + (0.2 if modal in ("shall", "must", "shall not", "must not") else 0.1) - (0.1 if inherited else 0)
    conf += 0.15 if len(subject.split()) >= 1 else 0
    conf += 0.15 if re.match(r"(?:be\s+)?\w+", action) and len(action.split()) >= 3 else 0
    desc = " ".join(sents)
    if inherited:
        desc = f"[Required under {inherited_from[0]}] {desc}"
    if len(desc) > 900:
        desc = desc[:897].rsplit(" ", 1)[0] + "…"
    return ObligationCandidate(
        clause_ref=clause_ref, text=desc, modality=modality, subject=subject or "Regulated entity",
        action=action, frequency=normalise_frequency(desc), deadlines=deadlines, thresholds=thresholds,
        elements=elements, confidence=round(min(conf, 0.99), 2), sentences=sents,
    )
