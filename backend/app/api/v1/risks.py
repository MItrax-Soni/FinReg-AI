from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ai_engine.risk_models.prioritization import load_report
from ai_engine.risk_models.scoring import DEFAULT_RISK_CONFIG, merge_config, validate_config
from app.core.database import get_db
from app.core.security import CurrentUser, require
from app.models import Organization, RiskAssessment, User
from app.repositories.scoped import get_owned, paginate, scoped
from app.schemas import serializers as S
from app.services import activity, risk as svc

router = APIRouter(prefix="/risks", tags=["risks"])


@router.get("")
def list_risks(category: str | None = None, rating: str | None = None, status: str | None = None, q: str | None = None,
               page: int = 1, page_size: int = 50, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("risks:read"))):
    query = scoped(RiskAssessment, cu.org_id)
    if category:
        query = query.where(RiskAssessment.category == category)
    if rating:
        query = query.where(RiskAssessment.residual_rating.in_(rating.split(",")))
    if status:
        query = query.where(RiskAssessment.status.in_(status.split(",")))
    if q:
        query = query.where(RiskAssessment.title.ilike(f"%{q}%"))
    return paginate(db, query.order_by(RiskAssessment.residual_score.desc(), RiskAssessment.id), page, page_size, S.risk)


@router.get("/heatmap")
def heatmap(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("risks:read"))):
    rows = db.scalars(scoped(RiskAssessment, cu.org_id)).all()
    by_cat: dict[str, dict] = {}
    for r in rows:
        c = by_cat.setdefault(r.category, {"category": r.category, "count": 0, "inherent": 0, "residual": 0})
        c["count"] += 1
        c["inherent"] += r.inherent_score
        c["residual"] += r.residual_score
    for c in by_cat.values():
        c["avg_inherent"] = round(c.pop("inherent") / c["count"], 1)
        c["avg_residual"] = round(c.pop("residual") / c["count"], 1)
    return {"inherent": svc.heatmap(db, cu.org_id), "residual": svc.heatmap(db, cu.org_id, residual=True),
            "by_category": sorted(by_cat.values(), key=lambda x: -x["avg_residual"]),
            "config": svc.org_config(db, cu.org_id)}


class RiskIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(default="", max_length=8000)
    category: str
    likelihood: int = Field(ge=1, le=5)
    impact: int = Field(ge=1, le=5)
    control_effectiveness: float = Field(default=0.0, ge=0, le=1)
    owner_id: int | None = None
    mitigation: str = Field(default="", max_length=8000)


@router.post("")
def create(body: RiskIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("risks:manage"))):
    if body.owner_id:
        get_owned(db, User, body.owner_id, cu.org_id)
    try:
        r = svc.create(db, cu.org_id, factors=[{"factor": "analyst_judgement", "detail": "Likelihood and impact set by user"}],
                       **body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    activity.record(db, "risk.create", org_id=cu.org_id, user_id=cu.id, entity_type="risk", entity_id=r.id, request=request)
    return S.risk(r)


@router.get("/config")
def get_config(db: Session = Depends(get_db), cu: CurrentUser = Depends(require("risks:read"))):
    org = db.get(Organization, cu.org_id)
    return {"config": svc.org_config(db, cu.org_id), "defaults": DEFAULT_RISK_CONFIG,
            "customised": bool((org.settings or {}).get("risk_config"))}


@router.put("/config")
def put_config(body: dict, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("risk_config:manage"))):
    cfg = merge_config(body)
    errors = validate_config(cfg)
    if errors:
        raise HTTPException(400, "; ".join(errors))
    org = db.get(Organization, cu.org_id)
    settings = dict(org.settings or {})
    settings["risk_config"] = body
    org.settings = settings
    db.commit()
    # Re-score open risks under the new configuration (history retained).
    n = 0
    for r in db.scalars(scoped(RiskAssessment, cu.org_id).where(RiskAssessment.status != "closed")):
        svc.apply_score(r, cfg, r.explanation.get("factors") if r.explanation else None, actor=cu.user.email)
        n += 1
    db.commit()
    activity.record(db, "risk.config_update", org_id=cu.org_id, user_id=cu.id, details={"rescored": n}, request=request)
    return {"config": cfg, "rescored": n}


@router.get("/prioritization-model")
def prioritization_model(cu: CurrentUser = Depends(require("risks:read"))):
    rep = load_report()
    if not rep:
        return {"available": False, "message": "The experimental prioritisation model has not been trained in this deployment."}
    return {"available": True, **rep}


@router.get("/{rid}")
def get_risk(rid: int, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("risks:read"))):
    return S.risk(get_owned(db, RiskAssessment, rid, cu.org_id))


class RiskUpdateIn(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=8000)
    likelihood: int | None = Field(default=None, ge=1, le=5)
    impact: int | None = Field(default=None, ge=1, le=5)
    control_effectiveness: float | None = Field(default=None, ge=0, le=1)
    owner_id: int | None = None
    status: str | None = Field(default=None, pattern="^(open|mitigating|accepted|closed)$")
    mitigation: str | None = Field(default=None, max_length=8000)
    rationale: str = Field(default="", max_length=2000)


@router.patch("/{rid}")
def update(rid: int, body: RiskUpdateIn, request: Request, db: Session = Depends(get_db), cu: CurrentUser = Depends(require("risks:manage"))):
    r = get_owned(db, RiskAssessment, rid, cu.org_id)
    ch = body.model_dump(exclude_unset=True, exclude={"rationale"})
    if body.owner_id:
        get_owned(db, User, body.owner_id, cu.org_id)
    if body.status == "accepted" and not body.rationale.strip():
        raise HTTPException(400, "A rationale is required to accept a risk")
    for k, v in ch.items():
        setattr(r, k, v)
    if {"likelihood", "impact", "control_effectiveness"} & ch.keys():
        factors = [f for f in (r.explanation or {}).get("factors", []) if f.get("factor") not in ("control_effectiveness",)]
        if body.rationale:
            factors.append({"factor": "manual_adjustment", "detail": body.rationale})
        svc.apply_score(r, svc.org_config(db, cu.org_id), factors, actor=cu.user.email)
    db.commit()
    activity.record(db, "risk.update", org_id=cu.org_id, user_id=cu.id, entity_type="risk", entity_id=r.id,
                    details={**{k: str(v) for k, v in ch.items()}, "rationale": body.rationale}, request=request)
    return S.risk(r)
