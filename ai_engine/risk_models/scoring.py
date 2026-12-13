"""Configurable, explainable risk scoring (Likelihood × Impact).

Project conventions (configurable per organisation, NOT universal regulatory standards):
* Likelihood and Impact on a 1–5 scale; inherent score = L × I (max 25).
* Bands: 1–4 Low, 5–9 Moderate, 10–15 High, 16–25 Critical.
* Residual risk applies control effectiveness (0–100%) as a reduction of likelihood and, to
  a lesser extent, impact — strong preventive controls mainly reduce likelihood.
"""
from __future__ import annotations

import copy
import math
from dataclasses import asdict, dataclass, field

DEFAULT_RISK_CONFIG = {
    "scale_max": 5,
    "bands": [{"min": 16, "label": "Critical"}, {"min": 10, "label": "High"}, {"min": 5, "label": "Moderate"}, {"min": 1, "label": "Low"}],
    "residual": {"likelihood_reduction_weight": 0.8, "impact_reduction_weight": 0.3},
    "finding_likelihood": {"Non-Compliant": 4, "Partially Compliant": 3, "Insufficient Evidence": 3, "Not Assessed": 2, "Compliant": 1},
    "missing_element_likelihood_step": 0.5,
    "categories": ["Regulatory Risk", "Operational Risk", "Financial Risk", "Cybersecurity Risk",
                   "Data Privacy Risk", "Third-Party Risk", "AML/KYC Risk"],
    "topic_to_category": {"kyc_cdd": "AML/KYC Risk", "aml_cft": "AML/KYC Risk", "sanctions": "AML/KYC Risk",
                          "cybersecurity": "Cybersecurity Risk", "data_privacy": "Data Privacy Risk",
                          "outsourcing_third_party": "Third-Party Risk", "financial_reporting": "Financial Risk",
                          "fraud": "Operational Risk", "payments": "Operational Risk", "record_keeping": "Regulatory Risk",
                          "digital_lending": "Regulatory Risk", "consumer_protection": "Regulatory Risk",
                          "risk_management": "Regulatory Risk", "securities_compliance": "Regulatory Risk"},
}


@dataclass
class RiskScore:
    likelihood: int
    impact: int
    inherent_score: int
    inherent_rating: str
    control_effectiveness: float
    residual_likelihood: int
    residual_impact: int
    residual_score: int
    residual_rating: str
    factors: list[dict] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def merge_config(overrides: dict | None) -> dict:
    cfg = copy.deepcopy(DEFAULT_RISK_CONFIG)
    for k, v in (overrides or {}).items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def validate_config(cfg: dict) -> list[str]:
    errors = []
    mins = [b["min"] for b in cfg["bands"]]
    if sorted(mins, reverse=True) != mins:
        errors.append("bands must be ordered by descending 'min'")
    if min(mins) != 1:
        errors.append("lowest band must start at 1")
    if max(mins) > cfg["scale_max"] ** 2:
        errors.append("a band starts above the maximum possible score")
    for k in ("likelihood_reduction_weight", "impact_reduction_weight"):
        if not 0 <= cfg["residual"][k] <= 1:
            errors.append(f"residual.{k} must be within [0,1]")
    return errors


def band(score: float, cfg: dict | None = None) -> str:
    cfg = cfg or DEFAULT_RISK_CONFIG
    for b in cfg["bands"]:
        if score >= b["min"]:
            return b["label"]
    return cfg["bands"][-1]["label"]


def _clamp(v: float, cfg) -> int:
    return int(max(1, min(cfg["scale_max"], round(v))))


def score(likelihood: int, impact: int, control_effectiveness: float = 0.0, cfg: dict | None = None,
          factors: list[dict] | None = None) -> RiskScore:
    cfg = cfg or DEFAULT_RISK_CONFIG
    L, I = _clamp(likelihood, cfg), _clamp(impact, cfg)
    ce = max(0.0, min(1.0, control_effectiveness))
    rl = _clamp(L - (L - 1) * ce * cfg["residual"]["likelihood_reduction_weight"], cfg)
    ri = _clamp(I - (I - 1) * ce * cfg["residual"]["impact_reduction_weight"], cfg)
    f = list(factors or [])
    f.append({"factor": "control_effectiveness", "value": f"{ce:.0%}",
              "effect": f"likelihood {L}→{rl}, impact {I}→{ri}"})
    return RiskScore(L, I, L * I, band(L * I, cfg), round(ce, 2), rl, ri, rl * ri, band(rl * ri, cfg), f)


def score_finding(status: str, missing_elements: int, topic_criticality: int, match_strength: float,
                  cfg: dict | None = None) -> RiskScore:
    """Risk of a compliance finding, with every input recorded as an explanation factor."""
    cfg = cfg or DEFAULT_RISK_CONFIG
    base_l = cfg["finding_likelihood"].get(status, 3)
    l_adj = min(missing_elements, 3) * cfg["missing_element_likelihood_step"]
    likelihood = base_l + l_adj
    factors = [
        {"factor": "assessment_status", "value": status, "effect": f"base likelihood {base_l}"},
        {"factor": "missing_elements", "value": missing_elements, "effect": f"+{l_adj:g} likelihood"},
        {"factor": "topic_criticality", "value": topic_criticality, "effect": f"impact {topic_criticality}"},
    ]
    # Existing documentation counts as partial control evidence (documentary only).
    ce = 0.0 if status in ("Non-Compliant", "Insufficient Evidence") else max(0.0, min(0.6, match_strength - 0.2))
    factors.append({"factor": "documented_control_strength", "value": round(match_strength, 2),
                    "effect": "treated as documentary control evidence (max 60%)"})
    return score(math.floor(likelihood + 0.5), topic_criticality, ce, cfg, factors)
