"""Administration: users, roles, activity logs, model evaluations and system status."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_engine.classification.topics import signals_available
from ai_engine.embeddings.embedder import embedder_status
from ai_engine.rag.providers import provider_status
from ai_engine.retrieval.hybrid import retriever
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, hash_password, require, validate_password_strength
from app.integrations.n8n import delivery_log
from app.models import ModelEvaluation, Organization, RegulatorySource, Role, SystemActivityLog, User
from app.repositories.scoped import get_owned, paginate, scoped
from app.schemas import serializers as S
from app.services import activity, dashboard
from app.services.index import build_in_background, index_status
from app.services.monitoring import scheduler_status

router = APIRouter(prefix="/admin", tags=["admin"])
settings = get_settings()


@router.get("/users")
def users(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("obligations:read"))):
    """Org directory (used for owner/assignee pickers). Full management requires users:manage."""
    return [S.user(u) for u in db.scalars(scoped(User, cu.org_id).order_by(User.full_name))]


@router.get("/roles")
def roles(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("users:manage"))):
    return [{"name": r.name, "display_name": r.display_name, "description": r.description,
             "permissions": sorted(p.code for p in r.permissions)} for r in db.scalars(select(Role).order_by(Role.id))]


class UserIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    title: str = Field(default="", max_length=120)
    role: str
    password: str = Field(min_length=12, max_length=200)


@router.post("/users")
def create_user(body: UserIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("users:manage"))):
    role = db.scalar(select(Role).where(Role.name == body.role))
    if not role:
        raise HTTPException(400, "Unknown role")
    errs = validate_password_strength(body.password)
    if errs:
        raise HTTPException(400, "Password needs " + ", ".join(errs))
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "A user with this email already exists")
    u = User(organization_id=cu.org_id, email=body.email.lower(), full_name=body.full_name, title=body.title,
             hashed_password=hash_password(body.password), role_id=role.id)
    db.add(u)
    db.commit()
    activity.record(db, "user.create", org_id=cu.org_id, user_id=cu.id, entity_type="user", entity_id=u.id,
                    details={"role": role.name}, request=request)
    return S.user(u)


class UserUpdateIn(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    title: str | None = Field(default=None, max_length=120)


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserUpdateIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("users:manage"))):
    u = get_owned(db, User, uid, cu.org_id)
    if u.id == cu.id and (body.is_active is False or (body.role and body.role != "admin")):
        raise HTTPException(400, "You cannot deactivate or demote your own account")
    if body.role:
        role = db.scalar(select(Role).where(Role.name == body.role))
        if not role:
            raise HTTPException(400, "Unknown role")
        u.role_id = role.id
    if body.is_active is not None:
        u.is_active = body.is_active
    if body.title is not None:
        u.title = body.title
    db.commit()
    db.refresh(u)
    activity.record(db, "user.update", org_id=cu.org_id, user_id=cu.id, entity_type="user", entity_id=u.id,
                    details=body.model_dump(exclude_unset=True), request=request)
    return S.user(u)


@router.get("/activity-logs")
def logs(action: str | None = None, user_id: int | None = None, outcome: str | None = None, page: int = 1, page_size: int = 50,
         db: Session = Depends(get_db), cu: CurrentUser = Depends(require("logs:read"))):
    q = scoped(SystemActivityLog, cu.org_id)
    if action:
        q = q.where(SystemActivityLog.action.like(f"{action}%"))
    if user_id:
        q = q.where(SystemActivityLog.user_id == user_id)
    if outcome:
        q = q.where(SystemActivityLog.outcome == outcome)
    return paginate(db, q.order_by(SystemActivityLog.created_at.desc()), page, page_size, S.activity_log)


@router.get("/model-evaluations")
def model_evaluations(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("system:read"))):
    rows = db.scalars(select(ModelEvaluation).order_by(ModelEvaluation.evaluated_at.desc())).all()
    return [S.model_eval(m) for m in rows]


@router.get("/system-status")
def system_status(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("system:read"))):
    sources = db.scalars(select(RegulatorySource)).all()
    return {
        "environment": settings.environment,
        "database": {"dialect": db.bind.dialect.name, "counts": dashboard.counts(db)},
        "llm_provider": provider_status(),
        "embeddings": embedder_status(),
        "reranker": retriever.reranker_status() if hasattr(retriever, "reranker_status") else None,
        "index": index_status(),
        "classifier_signals": signals_available(),
        "scheduler": scheduler_status(),
        "sources": {"total": len(sources), "automated": sum(1 for s in sources if s.automated),
                    "failing": [s.code for s in sources if s.consecutive_failures > 0]},
        "n8n": {"webhook_configured": bool(settings.n8n_webhook_url), "service_token_configured": bool(settings.service_token),
                "recent_deliveries": delivery_log()[-20:]},
    }


@router.post("/reindex")
def reindex(request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("users:manage"))):
    build_in_background()
    activity.record(db, "system.reindex", org_id=cu.org_id, user_id=cu.id, request=request)
    return {"status": "started"}


class OrgUpdateIn(BaseModel):
    business_units: list[str] | None = Field(default=None, max_length=50)
    jurisdictions: list[str] | None = None


@router.patch("/organization")
def update_org(body: OrgUpdateIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("users:manage"))):
    org = db.get(Organization, cu.org_id)
    if body.jurisdictions is not None:
        if not set(body.jurisdictions) <= {"US", "IN"}:
            raise HTTPException(400, "Supported jurisdictions: US, IN")
        org.jurisdictions = body.jurisdictions
    if body.business_units is not None:
        org.business_units = [b.strip()[:120] for b in body.business_units if b.strip()]
    db.commit()
    activity.record(db, "organization.update", org_id=cu.org_id, user_id=cu.id, details=body.model_dump(exclude_unset=True), request=request)
    return S.org(org)
