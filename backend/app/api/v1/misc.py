"""Dashboard, reports, simulations, notifications and global search."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require
from app.models import (AuditRecord, Notification, OrganizationObligation, PolicyDocument, OrganizationPolicy,
                        RegulatoryDocument, RegulatoryObligation, Regulation, Report, RiskAssessment, Simulation, utcnow)
from app.repositories.scoped import get_owned, paginate, scoped
from app.schemas import serializers as S
from app.services import activity, dashboard, reports, simulation

router = APIRouter()
settings = get_settings()


# ---------------------------------------------------------------- dashboard
@router.get("/dashboard/summary", tags=["dashboard"])
def dashboard_summary(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    return dashboard.summary(db, cu.org_id)


# ---------------------------------------------------------------- reports
@router.get("/reports/types", tags=["reports"])
def report_types(cu: CurrentUser = Depends(require("reports:generate"))):
    return [{"code": k, "title": v} for k, v in reports.REPORT_TYPES.items()]


class ReportIn(BaseModel):
    report_type: str
    format: str = Field(default="pdf", pattern="^(pdf|csv|xlsx)$")
    period_days: int = Field(default=90, ge=1, le=1825)
    jurisdiction: str | None = Field(default=None, pattern="^(US|IN)$")
    assessment_id: int | None = None
    audit_id: int | None = None


@router.post("/reports", tags=["reports"])
def generate_report(body: ReportIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("reports:generate"))):
    if body.report_type not in reports.REPORT_TYPES:
        raise HTTPException(400, "Unknown report type")
    if body.assessment_id:
        from app.models import ComplianceAssessment

        get_owned(db, ComplianceAssessment, body.assessment_id, cu.org_id)
    if body.audit_id:
        get_owned(db, AuditRecord, body.audit_id, cu.org_id)
    params = body.model_dump(exclude={"report_type", "format"}, exclude_none=True)
    try:
        r = reports.generate(db, cu.user.organization, cu.user, body.report_type, body.format, params)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    activity.record(db, "report.generate", org_id=cu.org_id, user_id=cu.id, entity_type="report", entity_id=r.id,
                    details={"type": body.report_type, "format": body.format}, request=request)
    return S.report(r)


@router.get("/reports", tags=["reports"])
def report_history(page: int = 1, page_size: int = 50, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("reports:generate"))):
    return paginate(db, scoped(Report, cu.org_id).order_by(Report.created_at.desc()), page, page_size, S.report)


@router.get("/reports/{rid}/download", tags=["reports"])
def download_report(rid: int, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("reports:generate"))):
    r = get_owned(db, Report, rid, cu.org_id)
    path = (settings.report_dir / r.file_path).resolve()
    if not str(path).startswith(str(Path(settings.report_dir).resolve())) or not path.exists():
        raise HTTPException(404, "Report file not available")
    activity.record(db, "report.download", org_id=cu.org_id, user_id=cu.id, entity_type="report", entity_id=r.id, request=request)
    media = {"pdf": "application/pdf", "csv": "text/csv",
             "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[r.format]
    return FileResponse(path, filename=Path(r.file_path).name, media_type=media)


# ---------------------------------------------------------------- simulations (hypothetical)
class SimulationIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    change_text: str = Field(min_length=20, max_length=8000)
    jurisdiction: str | None = Field(default=None, pattern="^(US|IN)$")
    authority: str | None = Field(default=None, max_length=20)
    change_type: str = Field(default="new_requirement", pattern="^(new_requirement|amendment|tightened_deadline|new_threshold)$")


@router.post("/simulations", tags=["simulation"])
def run_simulation(body: SimulationIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("simulation:run"))):
    s = simulation.run(db, org_id=cu.org_id, user_id=cu.id, **body.model_dump())
    activity.record(db, "simulation.run", org_id=cu.org_id, user_id=cu.id, entity_type="simulation", entity_id=s.id, request=request)
    return S.simulation(s)


@router.get("/simulations", tags=["simulation"])
def list_simulations(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("simulation:run"))):
    return [S.simulation(s) for s in db.scalars(scoped(Simulation, cu.org_id).order_by(Simulation.created_at.desc()).limit(50))]


@router.get("/simulations/{sid}", tags=["simulation"])
def get_simulation(sid: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("simulation:run"))):
    return S.simulation(get_owned(db, Simulation, sid, cu.org_id))


# ---------------------------------------------------------------- notifications
def _mine(cu: CurrentUser):
    return scoped(Notification, cu.org_id).where(or_(Notification.user_id == cu.id, Notification.user_id.is_(None)))


@router.get("/notifications", tags=["notifications"])
def notifications(unread_only: bool = False, limit: int = 50, db: Session = Depends(get_db), cu: CurrentUser = Depends(get_current_user)):
    q = _mine(cu)
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    rows = db.scalars(q.order_by(Notification.created_at.desc()).limit(min(limit, 200))).all()
    unread = len(db.scalars(_mine(cu).where(Notification.read_at.is_(None)).with_only_columns(Notification.id)).all())
    return {"items": [S.notification(n) for n in rows], "unread": unread}


@router.post("/notifications/{nid}/read", tags=["notifications"])
def mark_read(nid: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(get_current_user)):
    n = get_owned(db, Notification, nid, cu.org_id)
    if n.user_id not in (None, cu.id):
        raise HTTPException(404, "Notification not found")
    n.read_at = n.read_at or utcnow()
    db.commit()
    return {"ok": True}


@router.post("/notifications/read-all", tags=["notifications"])
def mark_all_read(db: Session = Depends(get_db), cu: CurrentUser = Depends(get_current_user)):
    db.execute(update(Notification).where(Notification.organization_id == cu.org_id, Notification.read_at.is_(None),
                                          or_(Notification.user_id == cu.id, Notification.user_id.is_(None)))
               .values(read_at=utcnow()))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- global search
@router.get("/search", tags=["search"])
def search(q: str, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("regulations:read"))):
    q = q.strip()
    if len(q) < 2:
        return {"results": []}
    like = f"%{q}%"
    out = []
    for r in db.scalars(select(Regulation).where(or_(Regulation.title.ilike(like), Regulation.citation.ilike(like))).limit(8)):
        out.append({"type": "regulation", "id": r.id, "title": r.title, "subtitle": f"{r.authority.code} · {r.citation}",
                    "href": f"/regulatory/{r.id}"})
    for d in db.scalars(select(RegulatoryDocument).where(RegulatoryDocument.title.ilike(like))
                        .order_by(RegulatoryDocument.publication_date.desc()).limit(8)):
        out.append({"type": "update", "id": d.id, "title": d.title, "subtitle": f"{d.authority.code} · {d.publication_date} · {d.severity}",
                    "href": f"/regulatory?update={d.id}"})
    if cu.can("obligations:read"):
        for e in db.scalars(scoped(OrganizationObligation, cu.org_id).join(RegulatoryObligation)
                            .where(RegulatoryObligation.description.ilike(like)).limit(6)):
            out.append({"type": "obligation", "id": e.id, "title": e.obligation.description[:140],
                        "subtitle": f"{e.obligation.regulation.citation} {e.obligation.clause_ref} · {e.status}",
                        "href": f"/obligations?entry={e.id}"})
    if cu.can("policies:read"):
        for p in db.scalars(scoped(PolicyDocument, cu.org_id).join(OrganizationPolicy).where(
                or_(OrganizationPolicy.title.ilike(like), PolicyDocument.filename.ilike(like))).limit(6)):
            out.append({"type": "policy", "id": p.id, "title": p.policy.title, "subtitle": p.filename, "href": f"/documents?doc={p.id}"})
    if cu.can("risks:read"):
        for r in db.scalars(scoped(RiskAssessment, cu.org_id).where(or_(RiskAssessment.title.ilike(like), RiskAssessment.code.ilike(like))).limit(6)):
            out.append({"type": "risk", "id": r.id, "title": r.title, "subtitle": f"{r.code} · {r.residual_rating}", "href": f"/risk?risk={r.id}"})
    return {"results": out}
