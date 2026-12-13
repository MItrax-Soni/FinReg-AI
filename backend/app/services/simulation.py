"""Simulation Mode: impact of a HYPOTHETICAL regulatory change.

Nothing produced here is a real regulatory update. Results are stored with
``data_origin = hypothetical_simulation`` and labelled as such everywhere they appear.
"""
from __future__ import annotations

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_engine.classification.topics import classify
from ai_engine.compliance_matching.evidence import guidance
from ai_engine.compliance_matching.obligations import extract_from_clause, required_elements
from ai_engine.embeddings.embedder import get_embedder
from ai_engine.retrieval.bm25 import tokenize
from app.models import InternalControl, OrganizationObligation, RegulatoryObligation, Regulation, Simulation

# Effort model (hours) — project conventions for rough workload estimation.
EFFORT = {"new_element": {"policy": 16, "process": 24, "training": 8, "testing": 8},
          "update_control": {"policy": 6, "process": 8, "training": 2, "testing": 4},
          "review_obligation": {"analysis": 3}}


def run(db: Session, *, org_id: int, user_id: int, title: str, change_text: str, jurisdiction: str | None,
        authority: str | None, change_type: str = "new_requirement") -> Simulation:
    topics = [t.code for t in classify(change_text, top_k=3) if t.score >= 0.15]
    cand = extract_from_clause("hypothetical", change_text, "", topics)
    elements = cand.elements if cand else required_elements(change_text, topics)
    q = select(RegulatoryObligation).join(Regulation).where(RegulatoryObligation.is_active.is_(True))
    if jurisdiction:
        q = q.where(Regulation.jurisdiction == jurisdiction)
    obls = db.scalars(q).all()
    emb = get_embedder()
    if obls:
        if emb is not None:
            cv = emb.encode([change_text], is_query=True)[0]
            ov = emb.encode([o.description[:1500] for o in obls])
            sims = ov @ cv
        else:
            ct = set(tokenize(change_text))
            sims = np.array([len(ct & set(tokenize(o.description))) / (len(ct) or 1) for o in obls])
        order = np.argsort(-sims)[:25]
        affected = [(obls[i], float(sims[i])) for i in order if sims[i] >= (0.62 if emb else 0.3)]
    else:
        affected = []
    register = {e.obligation_id: e for e in db.scalars(select(OrganizationObligation).where(OrganizationObligation.organization_id == org_id))}
    controls = db.scalars(select(InternalControl).where(InternalControl.organization_id == org_id)).all()
    impacted_controls = []
    if controls:
        if emb is not None:
            cvecs = emb.encode([c.description[:800] for c in controls])
            csims = cvecs @ emb.encode([change_text], is_query=True)[0]
        else:
            ct = set(tokenize(change_text))
            csims = np.array([len(ct & set(tokenize(c.description))) / (len(ct) or 1) for c in controls])
        for i in np.argsort(-csims)[:12]:
            if csims[i] >= (0.6 if emb else 0.3):
                c = controls[i]
                impacted_controls.append({"control_id": c.id, "code": c.code, "description": c.description[:300],
                                          "owner": c.owner, "similarity": round(float(csims[i]), 3)})
    hours = {"policy": 0, "process": 0, "training": 0, "testing": 0, "analysis": 0}
    breakdown = []
    for el in elements:
        covered = any(el["label"].split()[0].lower() in c["description"].lower() for c in impacted_controls)
        kind = "update_control" if covered else "new_element"
        for k, v in EFFORT[kind].items():
            hours[k] += v
        breakdown.append({"element": el["label"], "treatment": kind.replace("_", " "), "hours": sum(EFFORT[kind].values()),
                          "suggested_action": guidance(el["code"])["action"]})
    for _ in affected[:15]:
        hours["analysis"] += EFFORT["review_obligation"]["analysis"]
    total = sum(hours.values())
    result = {
        "label": "HYPOTHETICAL SIMULATION — not a real regulatory change",
        "detected_topics": topics,
        "parsed_obligation": {"modality": cand.modality, "subject": cand.subject, "action": cand.action,
                              "frequency": cand.frequency, "deadlines": cand.deadlines} if cand else None,
        "required_elements": elements,
        "affected_obligations": [{"obligation_id": o.id, "citation": o.regulation.citation, "clause": o.clause_ref,
                                  "authority": o.regulation.authority.code, "description": o.description[:300],
                                  "similarity": round(s, 3), "in_register": o.id in register,
                                  "register_status": register[o.id].status if o.id in register else None}
                                 for o, s in affected[:15]],
        "impacted_controls": impacted_controls,
        "workload": {"hours_by_activity": hours, "total_hours": total, "estimated_person_weeks": round(total / 35, 1),
                     "breakdown": breakdown,
                     "method": "Rule-of-thumb effort model (project convention): new control element = 56h; "
                               "update of an existing related control = 20h; review of each affected obligation = 3h."},
        "assumptions": ["Similarity thresholds identify *potentially* affected obligations; analyst confirmation required.",
                        "Effort figures are indicative planning estimates, not benchmarks."],
    }
    sim = Simulation(organization_id=org_id, title=title[:300],
                     scenario={"change_text": change_text, "jurisdiction": jurisdiction, "authority": authority,
                               "change_type": change_type}, result=result, created_by_id=user_id)
    db.add(sim)
    db.commit()
    return sim
