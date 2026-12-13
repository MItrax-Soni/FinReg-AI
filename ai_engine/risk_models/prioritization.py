"""EXPERIMENTAL finding-prioritisation model (synthetic data only).

No labelled real-world dataset of compliance-finding outcomes is available to this project.
To demonstrate the ML pipeline honestly we:

1. generate a SYNTHETIC dataset from an explicit, documented generating process
   (``generate_synthetic``) — the label is "finding escalated to a material issue",
2. train and cross-validate Logistic Regression, Random Forest, Gradient Boosting and XGBoost,
3. report metrics and feature importances, labelled as synthetic.

Metrics therefore measure how well each model *recovers the synthetic generating process*;
they say nothing about real-world predictive validity. Production prioritisation uses the
transparent rule-based L×I score; this model is displayed for comparison only.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ai_engine.config import MODELS_DIR

FEATURES = ["status_severity", "missing_elements", "topic_criticality", "match_strength", "days_open",
            "recent_regulatory_change", "prior_same_element_findings", "control_effectiveness", "overdue"]
MODEL_PATH = MODELS_DIR / "prioritization_model.joblib"
EVAL_PATH = MODELS_DIR / "prioritization_eval.json"

GENERATING_PROCESS = {
    "logit": "-4.0 + 0.9*status_severity + 0.35*missing_elements + 0.45*(topic_criticality-3) - 1.2*match_strength "
             "+ 0.012*days_open + 0.6*recent_regulatory_change + 0.3*prior_same_element_findings "
             "- 1.5*control_effectiveness + 0.8*overdue + 0.25*status_severity*missing_elements + N(0, 0.6)",
    "label": "escalated_to_material_issue = Bernoulli(sigmoid(logit))",
}


def generate_synthetic(n: int = 4000, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    status = rng.choice([0, 1, 1.5, 2], size=n, p=[0.3, 0.35, 0.1, 0.25])  # compliant, partial, insufficient, non-compliant
    missing = np.where(status == 0, 0, rng.poisson(1.5, n)).clip(0, 6)
    crit = rng.integers(2, 6, n)
    match = np.clip(rng.normal(0.55 - 0.15 * status, 0.15), 0, 1)
    days = rng.integers(0, 181, n)
    recent = rng.binomial(1, 0.2, n)
    prior = rng.poisson(0.8, n).clip(0, 5)
    ce = np.clip(rng.normal(0.5 - 0.15 * status, 0.2), 0, 1)
    overdue = rng.binomial(1, np.clip(days / 300, 0, 0.6))
    logit = (-4.0 + 0.9 * status + 0.35 * missing + 0.45 * (crit - 3) - 1.2 * match + 0.012 * days + 0.6 * recent
             + 0.3 * prior - 1.5 * ce + 0.8 * overdue + 0.25 * status * missing + rng.normal(0, 0.6, n))
    y = rng.binomial(1, 1 / (1 + np.exp(-logit)))
    X = np.column_stack([status, missing, crit, match, days, recent, prior, ce, overdue]).astype(np.float32)
    return X, y


def train_and_evaluate(n: int = 4000, seed: int = 7, folds: int = 5) -> dict:
    import joblib
    from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, brier_score_loss, f1_score, roc_auc_score
    from sklearn.model_selection import StratifiedKFold
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from xgboost import XGBClassifier

    X, y = generate_synthetic(n, seed)
    models = {
        "logistic_regression": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
        "random_forest": lambda: RandomForestClassifier(n_estimators=300, min_samples_leaf=5, random_state=seed, n_jobs=-1),
        "gradient_boosting": lambda: GradientBoostingClassifier(random_state=seed),
        "xgboost": lambda: XGBClassifier(n_estimators=300, max_depth=4, learning_rate=0.05, subsample=0.9,
                                         eval_metric="logloss", random_state=seed, n_jobs=2),
    }
    skf = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
    results = {}
    for name, make in models.items():
        aucs, aps, f1s, briers = [], [], [], []
        for tr, te in skf.split(X, y):
            m = make()
            m.fit(X[tr], y[tr])
            p = m.predict_proba(X[te])[:, 1]
            aucs.append(roc_auc_score(y[te], p))
            aps.append(average_precision_score(y[te], p))
            f1s.append(f1_score(y[te], (p >= 0.5).astype(int)))
            briers.append(brier_score_loss(y[te], p))
        results[name] = {"roc_auc": _ms(aucs), "avg_precision": _ms(aps), "f1@0.5": _ms(f1s), "brier": _ms(briers)}
    # Rule-based baseline (what production uses): residual-style L×I proxy.
    rule = (np.clip(1 + X[:, 0] * 1.5 + np.minimum(X[:, 1], 3) * 0.5, 1, 5) * X[:, 2]) * (1 - 0.5 * X[:, 7])
    results["rule_based_baseline"] = {"roc_auc": {"mean": round(float(roc_auc_score(y, rule)), 4), "std": 0.0},
                                      "note": "Rule-based L×I proxy evaluated on the full synthetic set (no training)."}
    best = max((k for k in results if k != "rule_based_baseline"), key=lambda k: results[k]["roc_auc"]["mean"])
    final = models[best]()
    final.fit(X, y)
    importances = _importances(final, best, X, y, seed)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": final, "features": FEATURES, "name": best}, MODEL_PATH)
    report = {
        "task": "finding_prioritisation", "data_provenance": "synthetic", "n_samples": int(n), "positive_rate": round(float(y.mean()), 4),
        "cv_folds": folds, "generating_process": GENERATING_PROCESS, "results": results, "selected_model": best,
        "feature_importance": importances, "trained_at": datetime.now(timezone.utc).isoformat(),
        "caveat": "Trained and evaluated on SYNTHETIC data. Metrics reflect recovery of the synthetic generating process, "
                  "not real-world predictive accuracy. Production prioritisation uses the rule-based L×I score.",
    }
    EVAL_PATH.write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def _ms(v):
    return {"mean": round(float(np.mean(v)), 4), "std": round(float(np.std(v)), 4)}


def _importances(model, name, X, y, seed):
    from sklearn.inspection import permutation_importance

    r = permutation_importance(model, X, y, n_repeats=5, random_state=seed, scoring="roc_auc")
    pairs = sorted(zip(FEATURES, r.importances_mean), key=lambda x: -x[1])
    return [{"feature": f, "importance": round(float(v), 4), "method": "permutation (ROC AUC drop)"} for f, v in pairs]


def load_report() -> dict | None:
    return json.loads(EVAL_PATH.read_text(encoding="utf-8")) if EVAL_PATH.exists() else None


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(train_and_evaluate(), indent=1)[:3000])
