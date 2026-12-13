"""Regulatory named-entity recognition.

A deterministic, auditable recogniser tuned for regulatory text. It recognises entity
types that generic NER models do not (citations, thresholds, durations, obligation
modality, regulated entity classes). An optional transformer NER model can be layered on
top for ORG/PER/LOC (``NER_TRANSFORMER_MODEL`` env var); it is off by default because
generic CoNLL models add little on regulatory prose and cost ~400 MB.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from functools import lru_cache

AUTHORITIES = {
    "RBI": [r"Reserve Bank of India", r"\bRBI\b", r"the Reserve Bank\b"],
    "SEBI": [r"Securities and Exchange Board of India", r"\bSEBI\b"],
    "IRDAI": [r"Insurance Regulatory and Development Authority", r"\bIRDAI?\b"],
    "FIU-IND": [r"Financial Intelligence Unit[- ]India", r"\bFIU-IND\b"],
    "NPCI": [r"National Payments Corporation of India", r"\bNPCI\b"],
    "MOF-IN": [r"Ministry of Finance"],
    "SEC": [r"Securities and Exchange Commission", r"\bthe Commission\b", r"\bSEC\b"],
    "FINCEN": [r"Financial Crimes Enforcement Network", r"\bFinCEN\b"],
    "FRB": [r"Federal Reserve( Board| System)?", r"Board of Governors of the Federal Reserve"],
    "OCC": [r"Office of the Comptroller of the Currency", r"\bOCC\b", r"Comptroller of the Currency"],
    "FDIC": [r"Federal Deposit Insurance Corporation", r"\bFDIC\b"],
    "FINRA": [r"Financial Industry Regulatory Authority", r"\bFINRA\b"],
    "CFPB": [r"Consumer Financial Protection Bureau", r"\bCFPB\b", r"\bthe Bureau\b"],
    "TREASURY": [r"Department of the Treasury", r"Treasury Department", r"\bOFAC\b"],
}

ENTITY_CLASSES = [
    "bank", "banks", "regulated entity", "regulated entities", "non-banking financial company", "nbfc",
    "broker", "dealer", "broker-dealer", "investment adviser", "investment company", "transfer agent",
    "payment aggregator", "payment system operator", "money services business", "credit union",
    "insurer", "insurance company", "lending service provider", "covered financial institution",
    "financial institution", "reporting entity", "reporting entities", "card issuer", "prepaid payment instrument issuer",
]

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("CITATION", re.compile(r"\b\d{1,2}\s+(?:CFR|C\.F\.R\.|U\.S\.C\.)\s+(?:part\s+)?\d+(?:\.\d+)?(?:\([a-z0-9]+\))*", re.I)),
    ("CITATION", re.compile(r"\b(?:Section|Sec\.|§)\s*\d+[A-Z]?(?:\([a-z0-9]+\))*(?:\s+of\s+the\s+[A-Z][\w ,]+?Act(?:,\s*\d{4})?)?")),
    ("CITATION", re.compile(r"\b[A-Z]{2,}(?:\.[A-Z]+)*\.?\s*No\.?\s*[A-Z0-9./-]{4,}", re.I)),
    ("CITATION", re.compile(r"\b(?:RBI|SEBI|DOR|DBR|DPSS)/\d{4}-\d{2,4}/\d+\b")),
    ("ACT", re.compile(r"\b(?:the\s+)?[A-Z][A-Za-z]+(?:\s+(?:of|and|[A-Z][A-Za-z]+))*\s+Act(?:,\s*\d{4})?\b")),
    ("DATE", re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}\b")),
    ("DATE", re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December),?\s+\d{4}\b")),
    ("DATE", re.compile(r"\b\d{4}-\d{2}-\d{2}\b")),
    ("MONEY", re.compile(r"(?:\$|USD\s?|₹|Rs\.?\s?|INR\s?)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:lakh|crore|million|billion))?", re.I)),
    ("MONEY", re.compile(r"\b\d[\d,]*(?:\.\d+)?\s?(?:lakh|crore)\b(?:\s+rupees)?", re.I)),
    ("PERCENT", re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|per\s?cent|percent)", re.I)),
    ("DURATION", re.compile(r"\b(?:within|at least|not later than|no later than|for a period of|every|once in)\s+(?:\w+\s+)?(?:\(\d+\)\s+)?\d*\s*(?:business\s+|calendar\s+|working\s+)?(?:hours?|days?|weeks?|months?|years?)\b", re.I)),
    ("DURATION", re.compile(r"\b(?:\d+|one|two|three|five|seven|eight|ten|thirty|sixty|ninety)\s+(?:\(\d+\)\s+)?(?:business\s+|calendar\s+|working\s+)?(?:hours?|days?|months?|years?)\b", re.I)),
    ("OBLIGATION_MODAL", re.compile(r"\b(?:shall not|must not|shall|must|is required to|are required to|should|may not)\b", re.I)),
]


@dataclass
class Entity:
    label: str
    text: str
    start: int
    end: int
    normalized: str | None = None


def extract_entities(text: str) -> list[Entity]:
    found: list[Entity] = []
    for code, pats in AUTHORITIES.items():
        for p in pats:
            for m in re.finditer(p, text):
                found.append(Entity("AUTHORITY", m.group(0), m.start(), m.end(), normalized=code))
    lowered = text.lower()
    for cls in ENTITY_CLASSES:
        for m in re.finditer(r"\b" + re.escape(cls) + r"\b", lowered):
            found.append(Entity("REGULATED_ENTITY", text[m.start():m.end()], m.start(), m.end(), normalized=cls.rstrip("s")))
    for label, pat in _PATTERNS:
        for m in pat.finditer(text):
            found.append(Entity(label, m.group(0).strip(), m.start(), m.end()))
    found.extend(_transformer_entities(text))
    return _resolve_overlaps(found)


def _resolve_overlaps(ents: list[Entity]) -> list[Entity]:
    """Keep the longest span when spans of the same label overlap."""
    ents.sort(key=lambda e: (e.label, e.start, -(e.end - e.start)))
    out: list[Entity] = []
    for e in ents:
        if out and out[-1].label == e.label and e.start < out[-1].end:
            continue
        out.append(e)
    out.sort(key=lambda e: e.start)
    return out


def summarise_entities(text: str) -> dict:
    """Compact, JSON-serialisable summary used for clause metadata."""
    ents = extract_entities(text)
    summary: dict[str, list[str]] = {}
    for e in ents:
        val = e.normalized or e.text
        bucket = summary.setdefault(e.label, [])
        if val not in bucket:
            bucket.append(val)
    return summary


def entities_as_dicts(text: str) -> list[dict]:
    return [asdict(e) for e in extract_entities(text)]


@lru_cache(maxsize=1)
def _transformer_pipeline():
    model = os.getenv("NER_TRANSFORMER_MODEL")
    if not model:
        return None
    try:
        from transformers import pipeline

        return pipeline("token-classification", model=model, aggregation_strategy="simple")
    except Exception:
        return None


def _transformer_entities(text: str) -> list[Entity]:
    nlp = _transformer_pipeline()
    if nlp is None:
        return []
    out = []
    for r in nlp(text[:4000]):
        out.append(Entity(f"ML_{r['entity_group']}", r["word"], int(r["start"]), int(r["end"])))
    return out
