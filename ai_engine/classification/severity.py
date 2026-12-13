"""Transparent severity classification for regulatory updates and changes.

Severity is computed from additive, documented rules. Every rule that fires is returned in
``factors`` so the UI can show *why* an update is rated Critical/High/etc. Weights live in
``DEFAULT_SEVERITY_CONFIG`` and can be overridden per organisation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

LEVELS = ["Informational", "Low", "Medium", "High", "Critical"]

DEFAULT_SEVERITY_CONFIG = {
    "doc_type_base": {
        "rule": 2.0, "final rule": 2.0, "directions": 2.0, "amendment directions": 2.0, "master direction": 2.0,
        "regulations": 2.0, "circular": 1.5, "master circular": 1.5, "proposed rule": 1.0, "notice": 0.5,
        "notification": 1.0, "repeal directions": 1.0, "guidelines": 1.0, "enforcement order": 0.25,
        "enforcement action": 0.25, "press release": 0.0, "report": 0.0, "filing": 0.0,
    },
    "high_impact_topics": {"kyc_cdd": 1.0, "aml_cft": 1.0, "sanctions": 1.0, "cybersecurity": 0.75,
                           "data_privacy": 0.5, "digital_lending": 0.5, "fraud": 0.5, "payments": 0.25,
                           "outsourcing_third_party": 0.25},
    "keyword_boosts": [
        [r"\b(prohibit|prohibition|special measure|penalt|cease and desist)\w*", 0.75, "Prohibition / penalty language"],
        [r"\b(with immediate effect|effective immediately|immediately)\b", 0.75, "Immediate effect"],
        [r"\b(shall|must|is required to|are required to)\b", 0.25, "Mandatory obligation language"],
        [r"\b(extension of|extends? the (compliance|effective) date|delay)\b", -0.5, "Deadline extension (relief)"],
        [r"\b(withdraw|repeal|rescind)\w*", -0.25, "Withdrawal / repeal"],
        [r"\b(request for (comment|information)|advance notice of proposed)\b", -0.5, "Consultation only"],
    ],
    "effective_within_days": [[30, 1.0, "Effective within 30 days"], [90, 0.5, "Effective within 90 days"]],
    "tracked_regulation_amended": 1.0,
    "thresholds": [[4.0, "Critical"], [3.0, "High"], [2.0, "Medium"], [1.0, "Low"], [-99, "Informational"]],
}


@dataclass
class SeverityResult:
    level: str
    score: float
    factors: list[dict] = field(default_factory=list)


def classify_update(*, doc_type: str, title: str, abstract: str = "", topics: list[str] | None = None,
                    effective_date: date | None = None, today: date | None = None,
                    affects_tracked_regulation: bool = False, config: dict | None = None) -> SeverityResult:
    cfg = config or DEFAULT_SEVERITY_CONFIG
    factors: list[dict] = []
    score = 0.0
    base = cfg["doc_type_base"].get((doc_type or "").strip().lower(), 0.5)
    score += base
    factors.append({"rule": "document_type", "detail": f"Document type '{doc_type}'", "weight": base})
    topic_w = 0.0
    for t in topics or []:
        w = cfg["high_impact_topics"].get(t, 0.0)
        if w > topic_w:
            topic_w = w
            top_topic = t
    if topic_w:
        score += topic_w
        factors.append({"rule": "topic_impact", "detail": f"High-impact topic: {top_topic}", "weight": topic_w})
    text = f"{title} {abstract}"
    for pattern, weight, label in cfg["keyword_boosts"]:
        if re.search(pattern, text, re.I):
            score += weight
            factors.append({"rule": "keyword", "detail": label, "weight": weight})
    if effective_date:
        today = today or date.today()
        delta = (effective_date - today).days
        if delta >= 0:
            for days, weight, label in cfg["effective_within_days"]:
                if delta <= days:
                    score += weight
                    factors.append({"rule": "effective_date", "detail": f"{label} ({effective_date.isoformat()})", "weight": weight})
                    break
    if affects_tracked_regulation:
        w = cfg["tracked_regulation_amended"]
        score += w
        factors.append({"rule": "tracked_regulation", "detail": "Amends a regulation in the organisation's tracked set", "weight": w})
    level = next(lbl for thr, lbl in cfg["thresholds"] if score >= thr)
    return SeverityResult(level=level, score=round(score, 2), factors=factors)


def classify_change(*, added: int, removed: int, modified: int, threshold_changes: int, modal_strengthened: int,
                    date_changes: int, topic_criticality: int) -> SeverityResult:
    """Severity of a regulation *version change* (used by change detection)."""
    factors = []
    score = 0.0

    def add(w, rule, detail):
        nonlocal score
        if w:
            score += w
            factors.append({"rule": rule, "detail": detail, "weight": round(w, 2)})

    add(min(added, 6) * 0.35, "clauses_added", f"{added} clause(s) added")
    add(min(removed, 6) * 0.25, "clauses_removed", f"{removed} clause(s) removed")
    add(min(modified, 10) * 0.15, "clauses_modified", f"{modified} clause(s) modified")
    add(threshold_changes * 0.5, "threshold_change", f"{threshold_changes} numeric threshold/amount change(s)")
    add(modal_strengthened * 0.5, "obligation_strengthened", f"{modal_strengthened} clause(s) with strengthened obligation language")
    add(date_changes * 0.25, "date_change", f"{date_changes} date/deadline change(s)")
    add((topic_criticality - 3) * 0.5, "topic_criticality", f"Topic criticality {topic_criticality}/5")
    if not (added or removed or modified):
        return SeverityResult("Informational", 0.0, [{"rule": "no_change", "detail": "No substantive textual change", "weight": 0}])
    level = next(lbl for thr, lbl in DEFAULT_SEVERITY_CONFIG["thresholds"] if score >= thr)
    return SeverityResult(level, round(score, 2), factors)
