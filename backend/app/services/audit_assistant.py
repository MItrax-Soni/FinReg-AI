"""AI Audit & Risk Assistant.

Deterministic analytics (missing evidence, recurring weaknesses, corrective actions,
checklists) computed from the database, plus an optional LLM narrative that is grounded
on — and only on — the computed JSON facts. Every recommendation carries a ``basis``:
``finding_evidence`` (traceable to specific findings) or ``general_practice`` (taxonomy rule).
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_engine.classification.taxonomy import load_taxonomy
from ai_engine.compliance_matching.evidence import guidance
from ai_engine.rag.providers import LLMError, get_provider
from app.models import (AuditChecklistItem, AuditFinding, AuditRecord, ComplianceAssessment, ComplianceFinding,
                        RegulatoryObligation, RemediationTask, RiskAssessment)


def generate_checklist(db: Session, audit: AuditRecord, max_items: int = 60) -> int:
    obls = db.scalars(select(RegulatoryObligation).where(RegulatoryObligation.regulation_id.in_(audit.regulation_ids or []),
                                                         RegulatoryObligation.is_active.is_(True),
                                                         RegulatoryObligation.assessable.is_(True))
                      .order_by(RegulatoryObligation.regulation_id, RegulatoryObligation.id)).all()
    existing = {i.obligation_id for i in db.scalars(select(AuditChecklistItem).where(AuditChecklistItem.audit_id == audit.id))}
    n = 0
    for o in obls[:max_items]:
        if o.id in existing:
            continue
        evidence = []
        for e in o.elements:
            evidence.extend(guidance(e["code"])["evidence"])
        db.add(AuditChecklistItem(organization_id=audit.organization_id, audit_id=audit.id, obligation_id=o.id,
                                  requirement=f"[{o.regulation.citation} {o.clause_ref}] {o.description[:600]}",
                                  expected_evidence=list(dict.fromkeys(evidence))[:6] or guidance("")["evidence"],
                                  basis="taxonomy_rule (general practice guidance)", order_index=n))
        n += 1
    db.commit()
    return n


def missing_evidence(db: Session, org_id: int, audit_id: int | None = None) -> list[dict]:
    q = select(AuditChecklistItem).where(AuditChecklistItem.organization_id == org_id)
    if audit_id:
        q = q.where(AuditChecklistItem.audit_id == audit_id)
    out = []
    for i in db.scalars(q):
        if not i.evidence_ids and i.status != "satisfactory":
            out.append({"checklist_item_id": i.id, "audit_id": i.audit_id, "requirement": i.requirement[:240],
                        "expected_evidence": i.expected_evidence, "status": i.status, "basis": "checklist_state"})
    return out


def recurring_weaknesses(db: Session, org_id: int) -> list[dict]:
    """Control elements missing across multiple findings/assessments — evidence-backed."""
    tax = load_taxonomy()
    counter: Counter = Counter()
    refs: dict[str, list] = defaultdict(list)
    for f in db.scalars(select(ComplianceFinding).where(ComplianceFinding.organization_id == org_id,
                                                        ComplianceFinding.reviewer_status != "rejected")):
        for e in f.missing_elements or []:
            counter[e["code"]] += 1
            refs[e["code"]].append({"finding_id": f.id, "assessment_id": f.assessment_id,
                                    "citation": f"{f.regulatory_reference.get('citation')} {f.regulatory_reference.get('clause')}"})
    out = []
    for code, n in counter.most_common(12):
        if n < 2:
            continue
        sample = refs[code][0]
        topic = next((t for t in tax.topics.values() for el in t.elements if el.code == code), None)
        label = next((el.label for t in tax.topics.values() for el in t.elements if el.code == code), code)
        out.append({"element": code, "label": label, "topic": topic.label if topic else None, "occurrences": n,
                    "assessments": len({r["assessment_id"] for r in refs[code]}),
                    "example_references": refs[code][:5], "recommended_action": guidance(code)["action"],
                    "basis": "finding_evidence", "example": sample})
    return out


def corrective_actions(db: Session, org_id: int, limit: int = 15) -> list[dict]:
    out = []
    q = (select(ComplianceFinding).where(ComplianceFinding.organization_id == org_id,
                                         ComplianceFinding.status.in_(["Non-Compliant", "Partially Compliant"]),
                                         ComplianceFinding.reviewer_status != "rejected")
         .order_by(ComplianceFinding.risk_score.desc()).limit(limit))
    for f in db.scalars(q):
        out.append({"finding_id": f.id, "risk_level": f.risk_level, "status": f.status,
                    "reference": f"{f.regulatory_reference.get('citation')} {f.regulatory_reference.get('clause')}",
                    "missing": [e["label"] for e in f.missing_elements], "action": f.recommended_action,
                    "basis": "finding_evidence + taxonomy_rule"})
    return out


def facts(db: Session, org_id: int) -> dict:
    fs = db.scalars(select(ComplianceFinding).where(ComplianceFinding.organization_id == org_id)).all()
    risks = db.scalars(select(RiskAssessment).where(RiskAssessment.organization_id == org_id)).all()
    tasks = db.scalars(select(RemediationTask).where(RemediationTask.organization_id == org_id)).all()
    afs = db.scalars(select(AuditFinding).where(AuditFinding.organization_id == org_id)).all()
    latest = db.scalars(select(ComplianceAssessment).where(ComplianceAssessment.organization_id == org_id,
                                                           ComplianceAssessment.status == "completed")
                        .order_by(ComplianceAssessment.completed_at.desc()).limit(3)).all()
    return {
        "findings_by_status": dict(Counter(f.status for f in fs)),
        "findings_by_risk": dict(Counter(f.risk_level for f in fs)),
        "findings_pending_review": sum(1 for f in fs if f.reviewer_status == "pending"),
        "risks_by_residual_rating": dict(Counter(r.residual_rating for r in risks)),
        "open_remediation_tasks": sum(1 for t in tasks if t.status in ("open", "in_progress")),
        "overdue_remediation_tasks": sum(1 for t in tasks if t.escalation_level > 0 and t.status in ("open", "in_progress")),
        "audit_findings_open": sum(1 for a in afs if a.status != "closed"),
        "recent_assessments": [{"name": a.name, "score": a.overall_score, "completed": a.completed_at.isoformat() if a.completed_at else None}
                               for a in latest],
        "recurring_weaknesses": [{"label": w["label"], "occurrences": w["occurrences"]} for w in recurring_weaknesses(db, org_id)[:6]],
    }


SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary_paragraphs": {"type": "array", "items": {"type": "string"}},
        "priorities": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "summary_paragraphs", "priorities"],
    "additionalProperties": False,
}


def management_summary(db: Session, org_id: int) -> dict:
    f = facts(db, org_id)
    provider = get_provider()
    deterministic = _template_summary(f)
    if not provider.generative:
        return {"mode": "template", "provider": "extractive", "facts": f, **deterministic,
                "note": "No generative model configured — summary produced from a deterministic template over live data."}
    try:
        res = provider.generate_json(
            "You write concise management summaries for a compliance committee. Use ONLY the JSON facts provided; "
            "do not invent numbers, regulations or events. Do not claim the organisation is compliant. Respond in JSON.",
            "<facts>\n" + json.dumps(f, default=str) + "\n</facts>\nWrite a management summary of the compliance position.",
            SUMMARY_SCHEMA, max_tokens=3000)
        return {"mode": "llm_grounded_on_facts", "provider": res.provider, "model": res.model, "facts": f, **res.data,
                "note": "Narrative generated by an LLM from the facts shown; verify figures against the facts block."}
    except LLMError as exc:
        return {"mode": "template", "provider": "extractive", "facts": f, **deterministic, "llm_error": str(exc)}


def _template_summary(f: dict) -> dict:
    st = f["findings_by_status"]
    total = sum(st.values())
    nc, pc = st.get("Non-Compliant", 0), st.get("Partially Compliant", 0)
    crit = f["findings_by_risk"].get("Critical", 0)
    paras = [
        f"{total} obligation-level findings are on record: {st.get('Compliant', 0)} documented as compliant, {pc} partially "
        f"compliant, {nc} non-compliant and {st.get('Insufficient Evidence', 0)} with insufficient evidence. "
        f"{f['findings_pending_review']} findings await human review.",
        f"There are {crit} critical-risk findings, {f['open_remediation_tasks']} open remediation tasks "
        f"({f['overdue_remediation_tasks']} escalated as overdue) and {f['audit_findings_open']} open audit findings.",
    ]
    if f["recurring_weaknesses"]:
        paras.append("Recurring control weaknesses: " + "; ".join(f"{w['label']} ({w['occurrences']}×)" for w in f["recurring_weaknesses"]) + ".")
    pri = [f"Resolve {crit} critical-risk findings" if crit else "Maintain review cadence",
           f"Complete review of {f['findings_pending_review']} pending findings"]
    if f["recurring_weaknesses"]:
        pri.append(f"Address recurring gap: {f['recurring_weaknesses'][0]['label']}")
    return {"headline": f"{nc + pc} open compliance gaps, {crit} critical", "summary_paragraphs": paras, "priorities": pri}
