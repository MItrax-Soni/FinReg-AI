from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, require
from app.models import (RegulatoryAuthority, RegulatoryClause, RegulatoryDocument, RegulatoryObligation, Regulation,
                        RegulationVersion, RemediationTask)
from app.repositories.scoped import paginate
from app.schemas import serializers as S
from app.services import activity, regulatory

router = APIRouter(tags=["regulatory-intelligence"])
SEVERITY_ORDER = ["Critical", "High", "Medium", "Low", "Informational"]


@router.get("/authorities")
def authorities(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    return [S.authority(a) for a in db.scalars(select(RegulatoryAuthority).order_by(RegulatoryAuthority.jurisdiction, RegulatoryAuthority.code))]


@router.get("/taxonomy/topics")
def taxonomy_topics(cu: CurrentUser = Depends(require("regulations:read"))):
    from ai_engine.classification.taxonomy import load_taxonomy

    tax = load_taxonomy()
    return {"version": tax.version,
            "topics": [{"code": t.code, "label": t.label, "criticality": t.criticality, "description": t.description,
                        "elements": [e.code for e in t.elements]} for t in tax.topics.values()]}


@router.get("/regulations")
def list_regulations(q: str | None = None, jurisdiction: str | None = None, authority: str | None = None,
                     category: str | None = None, verification: str | None = None, page: int = 1, page_size: int = 50,
                     db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    query = select(Regulation).join(RegulatoryAuthority)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Regulation.title.ilike(like), Regulation.citation.ilike(like), Regulation.summary.ilike(like)))
    if jurisdiction:
        query = query.where(Regulation.jurisdiction == jurisdiction)
    if authority:
        query = query.where(RegulatoryAuthority.code == authority)
    if category:
        query = query.where(Regulation.category == category)
    if verification:
        query = query.where(Regulation.verification_status == verification)
    return paginate(db, query.order_by(Regulation.jurisdiction, RegulatoryAuthority.code, Regulation.citation), page, page_size, S.regulation)


def _reg(db: Session, reg_id: int) -> Regulation:
    r = db.get(Regulation, reg_id)
    if not r:
        raise HTTPException(404, "Regulation not found")
    return r


@router.get("/regulations/{reg_id}")
def get_regulation(reg_id: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    r = _reg(db, reg_id)
    versions = db.scalars(select(RegulationVersion).where(RegulationVersion.regulation_id == r.id).order_by(RegulationVersion.version_date)).all()
    n_obl = len(db.scalars(select(RegulatoryObligation.id).where(RegulatoryObligation.regulation_id == r.id,
                                                                RegulatoryObligation.is_active.is_(True))).all())
    updates = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.regulation_id == r.id)
                         .order_by(RegulatoryDocument.publication_date.desc()).limit(10)).all()
    return {**S.regulation(r, detail=True), "versions": [S.version(v) for v in versions], "obligation_count": n_obl,
            "related_updates": [S.update(u) for u in updates]}


@router.get("/regulations/{reg_id}/versions/{version_id}/clauses")
def clauses(reg_id: int, version_id: int, q: str | None = None, db: Session = Depends(get_db),
            cu: CurrentUser = Depends(require("regulations:read"))):
    v = db.get(RegulationVersion, version_id)
    if not v or v.regulation_id != reg_id:
        raise HTTPException(404, "Version not found")
    query = select(RegulatoryClause).where(RegulatoryClause.version_id == version_id)
    if q:
        query = query.where(RegulatoryClause.text.ilike(f"%{q}%"))
    return {"version": S.version(v), "clauses": [S.clause(c) for c in db.scalars(query.order_by(RegulatoryClause.order_index))]}


@router.get("/regulations/{reg_id}/compare")
def compare(reg_id: int, from_version: int = Query(...), to_version: int = Query(...), db: Session = Depends(get_db),
            cu: CurrentUser = Depends(require("regulations:read"))):
    r = _reg(db, reg_id)
    try:
        return regulatory.compare(db, r, from_version, to_version, org_id=cu.org_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/regulations/{reg_id}/obligations")
def reg_obligations(reg_id: int, include_inactive: bool = False, db: Session = Depends(get_db),
                    cu: CurrentUser = Depends(require("regulations:read"))):
    _reg(db, reg_id)
    q = select(RegulatoryObligation).where(RegulatoryObligation.regulation_id == reg_id)
    if not include_inactive:
        q = q.where(RegulatoryObligation.is_active.is_(True))
    return [S.obligation(o) for o in db.scalars(q.order_by(RegulatoryObligation.id))]


@router.get("/obligation-library")
def obligation_library(q: str | None = None, jurisdiction: str | None = None, topic: str | None = None,
                       regulation_id: int | None = None, assessable_only: bool = False, page: int = 1, page_size: int = 50,
                       db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    query = select(RegulatoryObligation).join(Regulation).where(RegulatoryObligation.is_active.is_(True))
    if q:
        query = query.where(RegulatoryObligation.description.ilike(f"%{q}%"))
    if jurisdiction:
        query = query.where(Regulation.jurisdiction == jurisdiction)
    if regulation_id:
        query = query.where(RegulatoryObligation.regulation_id == regulation_id)
    if assessable_only:
        query = query.where(RegulatoryObligation.assessable.is_(True))
    rows = paginate(db, query.order_by(RegulatoryObligation.id), page, page_size if not topic else 200, S.obligation)
    if topic:
        rows["items"] = [o for o in rows["items"] if topic in (o["topics"] or [])]
    return rows


@router.get("/updates")
def list_updates(q: str | None = None, jurisdiction: str | None = None, authority: str | None = None,
                 severity: str | None = None, topic: str | None = None, doc_type: str | None = None,
                 date_from: date | None = None, date_to: date | None = None, sort: str = "date",
                 page: int = 1, page_size: int = 25, db: Session = Depends(get_db),
                 cu: CurrentUser = Depends(require("regulations:read"))):
    query = select(RegulatoryDocument).join(RegulatoryAuthority)
    if q:
        query = query.where(or_(RegulatoryDocument.title.ilike(f"%{q}%"), RegulatoryDocument.abstract.ilike(f"%{q}%")))
    if jurisdiction:
        query = query.where(RegulatoryDocument.jurisdiction == jurisdiction)
    if authority:
        query = query.where(RegulatoryAuthority.code.in_(authority.split(",")))
    if severity:
        query = query.where(RegulatoryDocument.severity.in_(severity.split(",")))
    if doc_type:
        query = query.where(RegulatoryDocument.doc_type == doc_type)
    if date_from:
        query = query.where(RegulatoryDocument.publication_date >= date_from)
    if date_to:
        query = query.where(RegulatoryDocument.publication_date <= date_to)
    if topic:
        query = query.where(RegulatoryDocument.topics.contains(topic)) if db.bind.dialect.name == "postgresql" \
            else query.where(RegulatoryDocument.topics.like(f'%"{topic}"%'))
    if sort == "severity":
        query = query.order_by(RegulatoryDocument.severity_score.desc(), RegulatoryDocument.publication_date.desc())
    else:
        query = query.order_by(RegulatoryDocument.publication_date.desc(), RegulatoryDocument.id.desc())
    return paginate(db, query, page, page_size, S.update)


@router.get("/updates/stats")
def update_stats(days: int = 90, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    since = date.today() - timedelta(days=days)
    rows = db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.publication_date >= since)).all()
    by_auth, by_sev, by_week = {}, {}, {}
    for d in rows:
        by_auth[d.authority.code] = by_auth.get(d.authority.code, 0) + 1
        by_sev[d.severity] = by_sev.get(d.severity, 0) + 1
        wk = (d.publication_date - timedelta(days=d.publication_date.weekday())).isoformat()
        by_week.setdefault(wk, {"week": wk})
        by_week[wk][d.jurisdiction] = by_week[wk].get(d.jurisdiction, 0) + 1
    return {"total": len(rows), "by_authority": by_auth, "by_severity": by_sev,
            "timeline": [by_week[k] for k in sorted(by_week)], "doc_types": sorted({d.doc_type for d in rows})}


@router.get("/updates/{update_id}")
def get_update(update_id: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    d = db.get(RegulatoryDocument, update_id)
    if not d:
        raise HTTPException(404, "Update not found")
    out = S.update(d)
    if d.regulation_id:
        out["regulation"] = S.regulation(db.get(Regulation, d.regulation_id))
    return out


class ReviewTaskIn(BaseModel):
    assignee_id: int | None = None
    due_in_days: int = Field(default=14, ge=1, le=365)
    notes: str = ""


@router.post("/updates/{update_id}/review-task")
def create_review_task(update_id: int, body: ReviewTaskIn, request: Request, db: Session = Depends(get_db),
                       cu: CurrentUser = Depends(require("remediation:manage"))):
    d = db.get(RegulatoryDocument, update_id)
    if not d:
        raise HTTPException(404, "Update not found")
    if body.assignee_id:
        from app.models import User

        u = db.get(User, body.assignee_id)
        if not u or u.organization_id != cu.org_id:
            raise HTTPException(400, "Assignee must belong to your organisation")
    t = RemediationTask(organization_id=cu.org_id, title=f"Impact review: {d.title[:200]}", source_type="regulatory_update",
                        source_id=d.id, description=f"{d.authority.code} {d.doc_type} published {d.publication_date}. "
                                                    f"Severity {d.severity}. Source: {d.url}\n{body.notes}",
                        assignee_id=body.assignee_id or cu.id, priority="High" if d.severity in ("Critical", "High") else "Medium",
                        due_date=date.today() + timedelta(days=body.due_in_days))
    db.add(t)
    db.commit()
    if t.assignee_id != cu.id:
        activity.notify(db, org_id=cu.org_id, user_id=t.assignee_id, title=f"Impact review assigned: {d.title[:150]}",
                        type_="task", severity="medium", link=f"/obligations?tab=remediation&task={t.id}")
    activity.record(db, "update.review_task_created", org_id=cu.org_id, user_id=cu.id, entity_type="remediation_task",
                    entity_id=t.id, details={"update_id": d.id}, request=request)
    return S.task(t)
