"""Internal control extraction from policy documents.

A control statement is a sentence in which the organisation commits to an action
("The Compliance Officer shall review…", "We perform quarterly reconciliations…").
Attributes are extracted with transparent rules: owner (role), frequency, and control type.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ai_engine.compliance_matching.obligations import normalise_frequency
from ai_engine.preprocessing.segment import Section, split_sentences

_COMMIT = re.compile(r"\b(shall|must|will|is responsible for|are responsible for|is required to|are required to|ensures?|performs?|maintains?|reviews?|conducts?|screens?|verif(?:y|ies))\b", re.I)
_OWNER = re.compile(
    r"\b(Board of Directors|Board|Audit Committee|Risk Committee|Chief Compliance Officer|Compliance Officer|Principal Officer|"
    r"Designated Director|MLRO|Money Laundering Reporting Officer|BSA Officer|Chief Information Security Officer|CISO|"
    r"Chief Risk Officer|CRO|Chief Technology Officer|CTO|Head of [A-Z][\w&]+(?: [A-Z][\w&]+)?|Internal Audit|"
    r"Compliance (?:team|department|function)|Operations team|Customer Onboarding team|IT Security team|Vendor Management Office)\b")
_DETECTIVE = re.compile(r"\b(review|monitor|reconcil|audit|test|inspect|detect|scan|surveil|sample)\w*", re.I)
_PREVENTIVE = re.compile(r"\b(approv|verif|restrict|authenticat|screen|encrypt|prevent|segregat|block|limit|train)\w*", re.I)
_CORRECTIVE = re.compile(r"\b(remediat|correct|escalat|report|notif|recover|restor|respond)\w*", re.I)


@dataclass
class ControlCandidate:
    section_ref: str
    section_title: str
    description: str
    owner: str | None
    frequency: str | None
    control_type: str


def control_type(text: str) -> str:
    scores = {"detective": len(_DETECTIVE.findall(text)), "preventive": len(_PREVENTIVE.findall(text)),
              "corrective": len(_CORRECTIVE.findall(text))}
    best = max(scores, key=scores.get)
    return best if scores[best] else "directive"


def extract_controls(sections: list[Section]) -> list[ControlCandidate]:
    out = []
    for sec in sections:
        for sent in split_sentences(sec.text):
            if len(sent) < 25 or not _COMMIT.search(sent):
                continue
            owner = _OWNER.search(sent)
            out.append(ControlCandidate(
                section_ref=sec.ref, section_title=sec.title, description=sent[:800],
                owner=owner.group(0) if owner else None, frequency=normalise_frequency(sent),
                control_type=control_type(sent),
            ))
    return out
