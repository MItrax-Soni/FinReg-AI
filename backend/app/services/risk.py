"""Risk register service."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_engine.risk_models.scoring import merge_config, score
from app.models import ComplianceFinding, Organization, RiskAssessment, utcnow


def org_config(db: Session, org_id: int) -> dict:
    org = db.get(Organization, org_id)
    return merge_config((org.settings or {}).get("risk_config"))


def next_code(db: Session, org_id: int) -> str:
    n = db.scalar(select(func.count(RiskAssessment.id)).where(RiskAssessment.organization_id == org_id)) or 0
    return f"RSK-{n + 1:04d}"


def apply_score(r: RiskAssessment, cfg: dict, factors: list[dict] | None = None, actor: str | None = None) -> None:
    s = score(r.likelihood, r.impact, r.control_effectiveness, cfg, factors)
    before = (r.inherent_score, r.residual_score) if r.id else None
    r.likelihood, r.impact = s.likelihood, s.impact
    r.inherent_score, r.inherent_rating = s.inherent_score, s.inherent_rating
    r.residual_likelihood, r.residual_impact = s.residual_likelihood, s.residual_impact
    r.residual_score, r.residual_rating = s.residual_score, s.residual_rating
    r.explanation = {"factors": s.factors, "formula": "inherent = L × I; residual = L' × I' after control effectiveness",
                     "bands": cfg["bands"]}
    r.priority_score = float(s.residual_score)
    if before:
        r.history = (r.history or []) + [{"at": utcnow().isoformat(), "by": actor, "inherent": before[0],
                                          "residual": before[1], "new_inherent": s.inherent_score, "new_residual": s.residual_score}]


def create(db: Session, org_id: int, *, title: str, description: str, category: str, likelihood: int, impact: int,
           control_effectiveness: float, owner_id: int | None, mitigation: str = "", finding_id: int | None = None,
           data_origin: str = "user_created", factors: list[dict] | None = None) -> RiskAssessment:
    cfg = org_config(db, org_id)
    if category not in cfg["categories"]:
        raise ValueError(f"Unknown category. Allowed: {', '.join(cfg['categories'])}")
    r = RiskAssessment(organization_id=org_id, code=next_code(db, org_id), title=title[:300], description=description,
                       category=category, likelihood=likelihood, impact=impact, control_effectiveness=control_effectiveness,
                       owner_id=owner_id, mitigation=mitigation, finding_id=finding_id, data_origin=data_origin,
                       inherent_score=0, inherent_rating="", residual_likelihood=0, residual_impact=0, residual_score=0,
                       residual_rating="")
    apply_score(r, cfg, factors)
    db.add(r)
    db.commit()
    return r


def from_finding(db: Session, f: ComplianceFinding, owner_id: int | None) -> RiskAssessment:
    existing = db.scalar(select(RiskAssessment).where(RiskAssessment.finding_id == f.id))
    if existing:
        return existing
    cfg = org_config(db, f.organization_id)
    topic = (f.obligation.topics or ["risk_management"])[0]
    category = cfg["topic_to_category"].get(topic, "Regulatory Risk")
    rd = f.risk_detail
    ref = f.regulatory_reference
    missing = ", ".join(e["label"] for e in f.missing_elements) or "documentation gap"
    return create(db, f.organization_id, title=f"{f.status}: {ref.get('citation')} {ref.get('clause')} — {missing}"[:300],
                  description=f"Derived from compliance finding #{f.id}. Obligation: {ref.get('obligation_text', '')[:500]}",
                  category=category, likelihood=rd["likelihood"], impact=rd["impact"],
                  control_effectiveness=rd["control_effectiveness"], owner_id=owner_id, mitigation=f.recommended_action,
                  finding_id=f.id, factors=[x for x in rd.get("factors", []) if x["factor"] != "control_effectiveness"],
                  data_origin="synthetic_demo" if db.get(Organization, f.organization_id).data_origin == "synthetic_demo" else "user_created")


def heatmap(db: Session, org_id: int, residual: bool = False) -> list[list[int]]:
    grid = [[0] * 5 for _ in range(5)]
    for r in db.scalars(select(RiskAssessment).where(RiskAssessment.organization_id == org_id, RiskAssessment.status != "closed")):
        L, I = (r.residual_likelihood, r.residual_impact) if residual else (r.likelihood, r.impact)
        grid[L - 1][I - 1] += 1
    return grid
