"""Executive Command Center aggregates — computed from live database state on every request."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (ComplianceAssessment, ComplianceFinding, Organization, OrganizationObligation, RegulatoryDocument,
                        RegulatorySource, RemediationTask, RiskAssessment)

OPEN_STATUSES = ("Non-Compliant", "Partially Compliant", "Insufficient Evidence")


def latest_assessments(db: Session, org_id: int) -> list[ComplianceAssessment]:
    """Latest completed assessment per jurisdiction scope."""
    rows = db.scalars(select(ComplianceAssessment).where(ComplianceAssessment.organization_id == org_id,
                                                         ComplianceAssessment.status == "completed")
                      .order_by(ComplianceAssessment.completed_at.desc())).all()
    seen, out = set(), []
    for a in rows:
        scope = a.jurisdiction or "MULTI"
        if scope not in seen:
            seen.add(scope)
            out.append(a)
    return out


def summary(db: Session, org_id: int) -> dict:
    org = db.get(Organization, org_id)
    today = date.today()
    latest = latest_assessments(db, org_id)
    latest_ids = [a.id for a in latest]
    findings = db.scalars(select(ComplianceFinding).where(ComplianceFinding.assessment_id.in_(latest_ids))).all() if latest_ids else []
    open_findings = [f for f in findings if f.status in OPEN_STATUSES and f.reviewer_status != "rejected"]
    risks = db.scalars(select(RiskAssessment).where(RiskAssessment.organization_id == org_id, RiskAssessment.status != "closed")).all()
    tasks = db.scalars(select(RemediationTask).where(RemediationTask.organization_id == org_id)).all()
    open_tasks = [t for t in tasks if t.status in ("open", "in_progress", "pending_verification")]
    juris = org.jurisdictions or ["IN", "US"]
    docs_30 = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.jurisdiction.in_(juris),
                                                          RegulatoryDocument.publication_date >= today - timedelta(days=30))).all()
    scores = [a.overall_score for a in latest if a.overall_score is not None]
    health = round(sum(scores) / len(scores), 1) if scores else None
    pending_review = sum(1 for f in findings if f.reviewer_status == "pending")

    deadlines = []
    for e in db.scalars(select(OrganizationObligation).where(OrganizationObligation.organization_id == org_id)):
        due = min([d for d in (e.due_date, e.next_review_at) if d], default=None)
        if due and due <= today + timedelta(days=30):
            deadlines.append({"type": "obligation", "id": e.id, "due": due.isoformat(), "overdue": due < today,
                              "title": f"{e.obligation.regulation.citation} {e.obligation.clause_ref} — {e.obligation.description[:90]}",
                              "owner": e.owner.full_name if e.owner else None, "status": e.status, "escalation": e.escalation_level})
    for t in open_tasks:
        if t.due_date and t.due_date <= today + timedelta(days=30):
            deadlines.append({"type": "remediation", "id": t.id, "due": t.due_date.isoformat(), "overdue": t.due_date < today,
                              "title": t.title, "owner": t.assignee.full_name if t.assignee else None, "status": t.status,
                              "escalation": t.escalation_level})
    deadlines.sort(key=lambda d: d["due"])

    # Regulatory update timeline: last 12 weeks by severity.
    since = today - timedelta(weeks=12)
    tl_docs = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.jurisdiction.in_(juris),
                                                          RegulatoryDocument.publication_date >= since)).all()
    weeks: dict[str, Counter] = defaultdict(Counter)
    for d in tl_docs:
        wk = (d.publication_date - timedelta(days=d.publication_date.weekday())).isoformat()
        weeks[wk][d.severity] += 1
    timeline = [{"week": w, **dict(c)} for w, c in sorted(weeks.items())]

    jur_status = []
    for j in juris:
        a = next((x for x in latest if x.jurisdiction == j), None)
        jf = [f for f in findings if a and f.assessment_id == a.id]
        jur_status.append({"jurisdiction": j, "assessment": a.name if a else None, "score": a.overall_score if a else None,
                           "assessed_at": a.completed_at.isoformat() if a and a.completed_at else None,
                           "status_counts": dict(Counter(f.status for f in jf)),
                           "updates_30d": sum(1 for d in docs_30 if d.jurisdiction == j)})

    trend = [{"date": a.completed_at.date().isoformat(), "score": a.overall_score, "name": a.name, "jurisdiction": a.jurisdiction}
             for a in db.scalars(select(ComplianceAssessment).where(ComplianceAssessment.organization_id == org_id,
                                                                    ComplianceAssessment.status == "completed")
                                 .order_by(ComplianceAssessment.completed_at)) if a.overall_score is not None]
    critical_updates = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.jurisdiction.in_(juris),
                                                                   RegulatoryDocument.severity.in_(["Critical", "High"]))
                                  .order_by(RegulatoryDocument.publication_date.desc()).limit(8)).all()
    sources = db.scalars(select(RegulatorySource).where(RegulatorySource.automated.is_(True))).all()
    last_sync = max((s.last_success_at for s in sources if s.last_success_at), default=None)
    return {
        "organization": {"id": org.id, "name": org.name, "data_origin": org.data_origin, "jurisdictions": juris},
        "kpis": {
            "compliance_health": health,
            "open_findings": len(open_findings),
            "critical_findings": sum(1 for f in open_findings if f.risk_level == "Critical"),
            "critical_risks": sum(1 for r in risks if r.residual_rating == "Critical"),
            "high_risks": sum(1 for r in risks if r.residual_rating == "High"),
            "regulatory_changes_30d": len(docs_30),
            "critical_changes_30d": sum(1 for d in docs_30 if d.severity in ("Critical", "High")),
            "pending_actions": pending_review + len(open_tasks),
            "pending_reviews": pending_review,
            "open_tasks": len(open_tasks),
            "overdue_items": sum(1 for d in deadlines if d["overdue"]),
        },
        "risk_distribution": {"by_rating": dict(Counter(r.residual_rating for r in risks)),
                              "by_category": dict(Counter(r.category for r in risks))},
        "finding_distribution": {"by_status": dict(Counter(f.status for f in findings)),
                                 "by_risk": dict(Counter(f.risk_level for f in open_findings))},
        "jurisdiction_status": jur_status,
        "update_timeline": timeline,
        "compliance_trend": trend,
        "upcoming_deadlines": deadlines[:15],
        "critical_updates": [{"id": d.id, "title": d.title, "authority": d.authority.code, "severity": d.severity,
                              "published": d.publication_date.isoformat() if d.publication_date else None, "doc_type": d.doc_type,
                              "url": d.url} for d in critical_updates],
        "data_freshness": {"last_successful_sync": last_sync.isoformat() if last_sync else None,
                           "computed_at": date.today().isoformat(),
                           "note": "All figures computed from live platform data at request time."},
        "health_methodology": "Mean documentary score of the latest completed assessment per jurisdiction "
                              "(Compliant=1, Partially=0.5, Non-Compliant=0; Insufficient Evidence excluded).",
    }


def counts(db: Session) -> dict:
    from app.models import DocumentChunk, RegulatoryObligation, Regulation

    return {"regulations": db.scalar(select(func.count(Regulation.id))),
            "obligations": db.scalar(select(func.count(RegulatoryObligation.id))),
            "chunks": db.scalar(select(func.count(DocumentChunk.id))),
            "updates": db.scalar(select(func.count(RegulatoryDocument.id)))}
