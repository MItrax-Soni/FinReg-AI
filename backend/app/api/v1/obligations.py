"""Obligation register, monitoring and remediation tasks."""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, require
from app.models import EvidenceDocument, OrganizationObligation, RegulatoryObligation, Regulation, RemediationTask, User, utcnow
from app.repositories.scoped import get_owned, paginate, scoped
from app.schemas import serializers as S
from app.services import activity
from app.services.monitoring import next_review, scan_deadlines, scheduler_status

router = APIRouter(tags=["obligations"])
REGISTER_STATUSES = ["Not Assessed", "Compliant", "Partially Compliant", "Non-Compliant", "Insufficient Evidence",
                     "In Remediation", "Not Applicable"]
TASK_STATUSES = ["open", "in_progress", "pending_verification", "completed", "cancelled"]


@router.get("/register")
def register(q: str | None = None, status: str | None = None, jurisdiction: str | None = None, owner_id: int | None = None,
             business_unit: str | None = None, overdue: bool = False, due_within_days: int | None = None,
             page: int = 1, page_size: int = 50, db: Session = Depends(get_db),
             cu: CurrentUser = Depends(require("obligations:read"))):
    query = scoped(OrganizationObligation, cu.org_id).join(RegulatoryObligation).join(Regulation)
    if q:
        query = query.where(or_(RegulatoryObligation.description.ilike(f"%{q}%"), Regulation.citation.ilike(f"%{q}%")))
    if status:
        query = query.where(OrganizationObligation.status.in_(status.split(",")))
    if jurisdiction:
        query = query.where(Regulation.jurisdiction == jurisdiction)
    if owner_id:
        query = query.where(OrganizationObligation.owner_id == owner_id)
    if business_unit:
        query = query.where(OrganizationObligation.business_unit == business_unit)
    today = date.today()
    if overdue:
        query = query.where(OrganizationObligation.due_date < today, OrganizationObligation.status != "Compliant")
    if due_within_days is not None:
        query = query.where(OrganizationObligation.due_date.between(today, today + timedelta(days=due_within_days)))
    query = query.order_by(OrganizationObligation.due_date.is_(None), OrganizationObligation.due_date, OrganizationObligation.id)
    return paginate(db, query, page, page_size, S.register_entry)


@router.get("/register/summary")
def register_summary(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("obligations:read"))):
    rows = db.scalars(scoped(OrganizationObligation, cu.org_id)).all()
    today = date.today()
    by_status: dict[str, int] = {}
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    return {"total": len(rows), "by_status": by_status,
            "overdue": sum(1 for r in rows if r.due_date and r.due_date < today and r.status != "Compliant"),
            "due_14d": sum(1 for r in rows if r.due_date and today <= r.due_date <= today + timedelta(days=14)),
            "unassigned": sum(1 for r in rows if not r.owner_id), "escalated": sum(1 for r in rows if r.escalation_level > 0),
            "evidence_missing": sum(1 for r in rows if r.evidence_status == "missing"),
            "scheduler": scheduler_status()}


class AddToRegisterIn(BaseModel):
    obligation_ids: list[int] = Field(min_length=1, max_length=500)
    owner_id: int | None = None
    business_unit: str = Field(default="", max_length=120)
    due_in_days: int | None = Field(default=None, ge=1, le=730)


@router.post("/register")
def add_to_register(body: AddToRegisterIn, request: Request, db: Session = Depends(get_db),
                    cu: CurrentUser = Depends(require("obligations:manage"))):
    if body.owner_id:
        get_owned(db, User, body.owner_id, cu.org_id)
    existing = {e.obligation_id for e in db.scalars(scoped(OrganizationObligation, cu.org_id)
                                                    .where(OrganizationObligation.obligation_id.in_(body.obligation_ids)))}
    added = 0
    for o in db.scalars(select(RegulatoryObligation).where(RegulatoryObligation.id.in_(body.obligation_ids),
                                                           RegulatoryObligation.is_active.is_(True))):
        if o.id in existing:
            continue
        db.add(OrganizationObligation(organization_id=cu.org_id, obligation_id=o.id, owner_id=body.owner_id,
                                      business_unit=body.business_unit, frequency=o.frequency,
                                      due_date=date.today() + timedelta(days=body.due_in_days) if body.due_in_days else None,
                                      next_review_at=next_review(o.frequency, date.today())))
        added += 1
    db.commit()
    activity.record(db, "register.add", org_id=cu.org_id, user_id=cu.id, details={"added": added}, request=request)
    return {"added": added, "skipped_existing": len(existing)}


class RegisterUpdateIn(BaseModel):
    owner_id: int | None = None
    business_unit: str | None = Field(default=None, max_length=120)
    due_date: date | None = None
    frequency: str | None = Field(default=None, max_length=40)
    status: str | None = None
    evidence_status: str | None = Field(default=None, pattern="^(missing|partial|documented|provided|verified)$")
    notes: str | None = Field(default=None, max_length=4000)
    mark_reviewed: bool = False


@router.patch("/register/{entry_id}")
def update_entry(entry_id: int, body: RegisterUpdateIn, request: Request, db: Session = Depends(get_db),
                 cu: CurrentUser = Depends(require("obligations:manage"))):
    e = get_owned(db, OrganizationObligation, entry_id, cu.org_id)
    changes = body.model_dump(exclude_unset=True)
    if "owner_id" in changes and body.owner_id:
        get_owned(db, User, body.owner_id, cu.org_id)
    if body.status and body.status not in REGISTER_STATUSES:
        raise HTTPException(400, f"status must be one of {REGISTER_STATUSES}")
    if body.status == "Compliant" and e.status != "Compliant" and not cu.can("findings:review"):
        raise HTTPException(403, "Marking an obligation Compliant requires reviewer authority")
    before = {k: getattr(e, k) for k in changes if hasattr(e, k)}
    for k, v in changes.items():
        if k != "mark_reviewed" and hasattr(e, k):
            setattr(e, k, v)
    if body.mark_reviewed:
        e.last_reviewed_at = date.today()
        e.next_review_at = next_review(e.frequency, date.today())
        e.escalation_level = 0
    if body.due_date and body.due_date >= date.today():
        e.escalation_level = 0
    db.commit()
    activity.record(db, "register.update", org_id=cu.org_id, user_id=cu.id, entity_type="register_entry", entity_id=e.id,
                    details={"before": {k: str(v) for k, v in before.items()}, "changes": {k: str(v) for k, v in changes.items()}},
                    request=request)
    return S.register_entry(e)


@router.post("/monitoring/scan")
def run_scan(request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("obligations:manage"))):
    """Runs the deadline / escalation scan now (the scheduler also runs it periodically)."""
    out = scan_deadlines(db)
    activity.record(db, "monitoring.scan", org_id=cu.org_id, user_id=cu.id, details=out, request=request)
    return out


# ---------------------------------------------------------------- remediation tasks
@router.get("/tasks")
def tasks(status: str | None = None, assignee_id: int | None = None, mine: bool = False, overdue: bool = False,
          page: int = 1, page_size: int = 50, db: Session = Depends(get_db),
          cu: CurrentUser = Depends(require("remediation:read"))):
    q = scoped(RemediationTask, cu.org_id)
    if status:
        q = q.where(RemediationTask.status.in_(status.split(",")))
    if mine:
        q = q.where(RemediationTask.assignee_id == cu.id)
    elif assignee_id:
        q = q.where(RemediationTask.assignee_id == assignee_id)
    if overdue:
        q = q.where(RemediationTask.due_date < date.today(), RemediationTask.status.notin_(["completed", "cancelled"]))
    return paginate(db, q.order_by(RemediationTask.due_date.is_(None), RemediationTask.due_date), page, page_size, S.task)


class TaskIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(default="", max_length=8000)
    assignee_id: int | None = None
    priority: str = Field(default="Medium", pattern="^(Low|Medium|High|Critical)$")
    due_date: date | None = None
    source_type: str = Field(default="obligation", pattern="^(finding|risk|obligation|regulatory_update|audit_finding|manual)$")
    source_id: int | None = None


@router.post("/tasks")
def create_task(body: TaskIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("remediation:manage"))):
    if body.assignee_id:
        get_owned(db, User, body.assignee_id, cu.org_id)
    t = RemediationTask(organization_id=cu.org_id, **body.model_dump())
    db.add(t)
    db.commit()
    if t.assignee_id and t.assignee_id != cu.id:
        activity.notify(db, org_id=cu.org_id, user_id=t.assignee_id, title=f"Task assigned: {t.title[:150]}", type_="task",
                        severity="medium", link=f"/obligations?tab=remediation&task={t.id}")
    activity.record(db, "remediation.create", org_id=cu.org_id, user_id=cu.id, entity_type="remediation_task", entity_id=t.id, request=request)
    return S.task(t)


class TaskUpdateIn(BaseModel):
    status: str | None = None
    assignee_id: int | None = None
    priority: str | None = Field(default=None, pattern="^(Low|Medium|High|Critical)$")
    due_date: date | None = None
    completion_notes: str | None = Field(default=None, max_length=8000)
    evidence_ids: list[int] | None = None


@router.patch("/tasks/{task_id}")
def update_task(task_id: int, body: TaskUpdateIn, request: Request, db: Session = Depends(get_db),
                cu: CurrentUser = Depends(require("remediation:manage"))):
    t = get_owned(db, RemediationTask, task_id, cu.org_id)
    changes = body.model_dump(exclude_unset=True)
    if body.status and body.status not in TASK_STATUSES:
        raise HTTPException(400, f"status must be one of {TASK_STATUSES}")
    if body.assignee_id:
        get_owned(db, User, body.assignee_id, cu.org_id)
    if body.evidence_ids:
        for eid in body.evidence_ids:
            get_owned(db, EvidenceDocument, eid, cu.org_id)
    # Closing requires a human verifier distinct from the assignee (four-eyes), and evidence or notes.
    if body.status == "completed":
        if t.status != "pending_verification":
            raise HTTPException(400, "Move the task to pending_verification (with evidence) before completing it")
        if t.assignee_id == cu.id:
            raise HTTPException(403, "Completion must be verified by someone other than the assignee")
        if not (t.evidence_ids or body.evidence_ids or t.completion_notes or body.completion_notes):
            raise HTTPException(400, "Evidence or completion notes are required")
        t.completed_at, t.verified_by_id = utcnow(), cu.id
    for k, v in changes.items():
        setattr(t, k, v)
    db.commit()
    activity.record(db, "remediation.update", org_id=cu.org_id, user_id=cu.id, entity_type="remediation_task", entity_id=t.id,
                    details={k: str(v) for k, v in changes.items()}, request=request)
    return S.task(t)
