from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import CurrentUser, require
from app.models import ComplianceAssessment, ComplianceFinding, ObligationControlMapping, PolicySection, RemediationTask, User
from app.repositories.scoped import get_owned, paginate, scoped
from app.schemas import serializers as S
from app.services import activity, assessments, risk as risk_svc

router = APIRouter(tags=["assessments"])
STATUSES = ["Compliant", "Partially Compliant", "Non-Compliant", "Not Assessed", "Insufficient Evidence"]


class AssessmentIn(BaseModel):
    name: str = Field(min_length=3, max_length=300)
    regulation_ids: list[int] = Field(min_length=1, max_length=30)
    policy_document_ids: list[int] = Field(min_length=1, max_length=30)
    llm_review: bool = False


@router.post("/assessments")
def create(body: AssessmentIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("assessments:run"))):
    try:
        a = assessments.start(db, org_id=cu.org_id, user_id=cu.id, name=body.name, regulation_ids=body.regulation_ids,
                              policy_document_ids=body.policy_document_ids, llm_review=body.llm_review)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    activity.record(db, "assessment.start", org_id=cu.org_id, user_id=cu.id, entity_type="assessment", entity_id=a.id,
                    details=body.model_dump(), request=request)
    return S.assessment(a)


@router.get("/assessments")
def list_assessments(page: int = 1, page_size: int = 50, db: Session = Depends(get_db),
                     cu: CurrentUser = Depends(require("assessments:read"))):
    return paginate(db, scoped(ComplianceAssessment, cu.org_id).order_by(ComplianceAssessment.created_at.desc()), page, page_size,
                    S.assessment)


@router.get("/assessments/{aid}")
def get_assessment(aid: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("assessments:read"))):
    a = get_owned(db, ComplianceAssessment, aid, cu.org_id)
    return S.assessment(a)


@router.get("/assessments/{aid}/findings")
def findings(aid: int, status: str | None = None, risk_level: str | None = None, reviewer_status: str | None = None,
             topic: str | None = None, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("assessments:read"))):
    get_owned(db, ComplianceAssessment, aid, cu.org_id)
    q = scoped(ComplianceFinding, cu.org_id).where(ComplianceFinding.assessment_id == aid)
    if status:
        q = q.where(ComplianceFinding.status.in_(status.split(",")))
    if risk_level:
        q = q.where(ComplianceFinding.risk_level.in_(risk_level.split(",")))
    if reviewer_status:
        q = q.where(ComplianceFinding.reviewer_status == reviewer_status)
    rows = [S.finding(f) for f in db.scalars(q.order_by(ComplianceFinding.risk_score.desc(), ComplianceFinding.id))]
    if topic:
        rows = [r for r in rows if topic in (r["topics"] or [])]
    return rows


@router.get("/findings")
def all_findings(status: str | None = None, risk_level: str | None = None, reviewer_status: str | None = None,
                 page: int = 1, page_size: int = 50, db: Session = Depends(get_db),
                 cu: CurrentUser = Depends(require("assessments:read"))):
    q = scoped(ComplianceFinding, cu.org_id)
    if status:
        q = q.where(ComplianceFinding.status.in_(status.split(",")))
    if risk_level:
        q = q.where(ComplianceFinding.risk_level.in_(risk_level.split(",")))
    if reviewer_status:
        q = q.where(ComplianceFinding.reviewer_status == reviewer_status)
    return paginate(db, q.order_by(ComplianceFinding.risk_score.desc(), ComplianceFinding.id.desc()), page, page_size, S.finding)


@router.get("/findings/{fid}")
def finding_detail(fid: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("assessments:read"))):
    f = get_owned(db, ComplianceFinding, fid, cu.org_id)
    maps = db.scalars(select(ObligationControlMapping).where(ObligationControlMapping.assessment_id == f.assessment_id,
                                                             ObligationControlMapping.obligation_id == f.obligation_id,
                                                             ObligationControlMapping.organization_id == cu.org_id)
                      .order_by(ObligationControlMapping.rank)).all()
    secs = {s.id: s for s in db.scalars(select(PolicySection).where(PolicySection.id.in_([m.policy_section_id for m in maps if m.policy_section_id])))}
    tasks = db.scalars(scoped(RemediationTask, cu.org_id).where(RemediationTask.finding_id == f.id)).all()
    return {**S.finding(f), "obligation": S.obligation(f.obligation),
            "mappings": [{"rank": m.rank, "combined_score": m.combined_score, "semantic_score": m.semantic_score,
                          "lexical_score": m.lexical_score, "taxonomy_score": m.taxonomy_score, "method": m.method,
                          "section": ({"id": secs[m.policy_section_id].id, "ref": secs[m.policy_section_id].section_ref,
                                       "title": secs[m.policy_section_id].title, "document_id": secs[m.policy_section_id].document_id}
                                      if m.policy_section_id in secs else None)} for m in maps],
            "remediation_tasks": [S.task(t) for t in tasks]}


class ReviewIn(BaseModel):
    decision: str = Field(pattern="^(approved|rejected|modified)$")
    status: str | None = None
    risk_level: str | None = Field(default=None, pattern="^(Low|Moderate|High|Critical)$")
    notes: str = Field(default="", max_length=4000)


@router.post("/findings/{fid}/review")
def review(fid: int, body: ReviewIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("findings:review"))):
    f = get_owned(db, ComplianceFinding, fid, cu.org_id)
    before = {"status": f.status, "reviewer_status": f.reviewer_status}
    try:
        assessments.review(db, f, user_id=cu.id, decision=body.decision, status=body.status, notes=body.notes, risk_level=body.risk_level)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    activity.record(db, "finding.review", org_id=cu.org_id, user_id=cu.id, entity_type="finding", entity_id=f.id,
                    details={"before": before, "decision": body.decision, "status": f.status}, request=request)
    return S.finding(f)


class RiskFromFindingIn(BaseModel):
    owner_id: int | None = None


@router.post("/findings/{fid}/risk")
def risk_from_finding(fid: int, body: RiskFromFindingIn, request: Request, db: Session = Depends(get_db),
                      cu: CurrentUser = Depends(require("risks:manage"))):
    f = get_owned(db, ComplianceFinding, fid, cu.org_id)
    if body.owner_id:
        get_owned(db, User, body.owner_id, cu.org_id)
    r = risk_svc.from_finding(db, f, body.owner_id or cu.id)
    activity.record(db, "risk.from_finding", org_id=cu.org_id, user_id=cu.id, entity_type="risk", entity_id=r.id,
                    details={"finding_id": f.id}, request=request)
    return S.risk(r)


class TaskFromFindingIn(BaseModel):
    assignee_id: int | None = None
    due_in_days: int = Field(default=30, ge=1, le=365)
    title: str | None = Field(default=None, max_length=300)


@router.post("/findings/{fid}/remediation")
def task_from_finding(fid: int, body: TaskFromFindingIn, request: Request, db: Session = Depends(get_db),
                      cu: CurrentUser = Depends(require("remediation:manage"))):
    f = get_owned(db, ComplianceFinding, fid, cu.org_id)
    if body.assignee_id:
        get_owned(db, User, body.assignee_id, cu.org_id)
    ref = f.regulatory_reference or {}
    t = RemediationTask(organization_id=cu.org_id, title=body.title or f"Remediate: {ref.get('citation', '')} {ref.get('clause', '')} — {f.status}"[:300],
                        description=f.recommended_action, source_type="finding", source_id=f.id, finding_id=f.id,
                        assignee_id=body.assignee_id or cu.id,
                        priority={"Critical": "Critical", "High": "High"}.get(f.risk_level, "Medium"),
                        due_date=date.today() + timedelta(days=body.due_in_days))
    db.add(t)
    db.commit()
    if t.assignee_id != cu.id:
        activity.notify(db, org_id=cu.org_id, user_id=t.assignee_id, title=f"Remediation task assigned: {t.title[:150]}",
                        type_="task", severity="medium", link=f"/obligations?tab=remediation&task={t.id}")
    activity.record(db, "remediation.create", org_id=cu.org_id, user_id=cu.id, entity_type="remediation_task", entity_id=t.id,
                    details={"finding_id": f.id}, request=request)
    return S.task(t)
