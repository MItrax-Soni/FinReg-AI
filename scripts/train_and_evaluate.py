"""Train the ML components that FinReg AI ships and evaluate every engine; store results.

1. Supervised topic classifier (TF-IDF + logistic regression), distant supervision from
   curator categories, grouped CV by regulation, compared against keyword and embedding baselines.
2. Experimental finding-prioritisation model on SYNTHETIC data (ai_engine.risk_models.prioritization).
3. Retrieval evaluation (BM25 / dense / hybrid / hybrid+rerank) on the developer-annotated gold set.
4. Copilot evaluation (citation validity, unanswerable handling) with the configured provider.
5. Gap-engine element-level evaluation against data/demo/ANSWER_KEY.json.

Every result is written to data/models/evaluations/*.json and to the model_evaluations table,
with its data provenance. Requires a seeded database (scripts/seed_demo.py).
Usage: python scripts/train_and_evaluate.py [--skip-copilot]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

import numpy as np  # noqa: E402
from sqlalchemy import select  # noqa: E402

from ai_engine.config import MODELS_DIR  # noqa: E402

EVAL_DIR = MODELS_DIR / "evaluations"


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _save(db, name: str, report: dict, *, model_name: str, version: str, task: str, provenance: str, notes: str = "",
          artifact: str | None = None):
    from app.models import ModelEvaluation

    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    (EVAL_DIR / f"{name}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    metrics = report.get("metrics") or report.get("results") or {}
    db.add(ModelEvaluation(model_name=model_name, model_version=version, task=task, metrics=metrics,
                           dataset={k: report[k] for k in ("n_samples", "n_queries", "n_clauses", "n_regulations", "classes",
                                                             "n_answerable", "n_unanswerable") if k in report},
                           data_provenance=provenance, notes=notes or report.get("caveat", ""), artifact_path=artifact))
    db.commit()


# ------------------------------------------------------------------ 1. topic classifier
def train_topic_classifier(db) -> dict:
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import GroupKFold
    from sklearn.pipeline import make_pipeline

    from ai_engine.classification.topics import MODEL_PATH, embedding_scores, keyword_scores, reset_supervised_cache
    from app.models import RegulatoryClause, Regulation

    regs = {r.id: r for r in db.scalars(select(Regulation))}
    rows = db.execute(select(RegulatoryClause.text, RegulatoryClause.heading, RegulatoryClause.regulation_id)
                      .join(Regulation, Regulation.current_version_id == RegulatoryClause.version_id)).all()
    texts = [f"{h}. {t}" if h else t for t, h, _ in rows if len(t) > 80]
    y = np.array([regs[r].category for t, h, r in rows if len(t) > 80])
    groups = np.array([r for t, h, r in rows if len(t) > 80])
    # Cap very large regulations so one document does not dominate training.
    rng = np.random.default_rng(7)
    keep = []
    for g in np.unique(groups):
        idx = np.where(groups == g)[0]
        keep.extend(rng.choice(idx, size=min(len(idx), 250), replace=False))
    keep = np.array(sorted(keep))
    texts = [texts[i] for i in keep]
    y, groups = y[keep], groups[keep]
    classes = sorted(set(y))
    n_groups = len(set(groups))
    folds = min(5, n_groups)
    preds_sup, preds_kw, preds_emb = np.empty(len(y), dtype=object), np.empty(len(y), dtype=object), np.empty(len(y), dtype=object)

    def make():
        return make_pipeline(TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=40000, sublinear_tf=True),
                             LogisticRegression(max_iter=2000, C=4.0, class_weight="balanced"))

    for tr, te in GroupKFold(n_splits=folds).split(texts, y, groups):
        m = make()
        m.fit([texts[i] for i in tr], y[tr])
        preds_sup[te] = m.predict([texts[i] for i in te])
    for i, t in enumerate(texts):
        kw, _ = keyword_scores(t)
        preds_kw[i] = max(kw, key=kw.get) if kw and max(kw.values()) > 0 else "none"
    emb = embedding_scores(texts)
    if emb is not None:
        for i, e in enumerate(emb):
            preds_emb[i] = max(e, key=e.get)

    def rep(p):
        mask = np.array([x is not None for x in p])
        return {"accuracy": round(float(accuracy_score(y[mask], p[mask])), 4),
                "macro_f1": round(float(f1_score(y[mask], p[mask], average="macro", labels=classes, zero_division=0)), 4)}

    sup_m, kw_m = rep(preds_sup), rep(preds_kw)
    # Deployment gate: the supervised signal is only used in production if it beats the transparent
    # keyword baseline under grouped CV. Otherwise it is not deployed (and any old artifact removed).
    deployed = sup_m["macro_f1"] >= kw_m["macro_f1"]
    if deployed:
        final = make().fit(texts, y)
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump({"pipeline": final, "classes": classes, "meta": {"trained_at": datetime.now(timezone.utc).isoformat(),
                                                                      "labels": "distant supervision (curator category of parent regulation)"}},
                    MODEL_PATH)
    elif MODEL_PATH.exists():
        MODEL_PATH.unlink()
    reset_supervised_cache()
    report = {
        "deployed": deployed,
        "deployment_rule": "deploy only if grouped-CV macro-F1 >= keyword baseline",
        "task": "topic_classification", "n_clauses": len(texts), "n_regulations": n_groups, "classes": classes,
        "class_counts": dict(Counter(y.tolist())), "cv": f"GroupKFold(n_splits={folds}) grouped by regulation",
        "metrics": {"supervised_tfidf_lr": rep(preds_sup), "keyword_baseline": rep(preds_kw),
                    **({"embedding_zero_shot": rep(preds_emb)} if emb is not None else {})},
        "caveat": ("Labels are distant (each clause inherits its regulation's curator category), so clause-level label noise is "
                   "substantial and several classes have only 1–3 regulations; grouped CV means some classes are unseen in "
                   "training folds. Numbers measure agreement with document-level categories, not clause-level accuracy."),
    }
    _save(db, "topic_classifier", report, model_name="topic_classifier_tfidf_lr", version="1.0", task="topic_classification",
          provenance="official_corpus (distant labels)", artifact=str(MODEL_PATH.relative_to(ROOT)) if deployed else None,
          notes=("DEPLOYED. " if deployed else "NOT DEPLOYED: underperformed the keyword baseline under grouped CV. ") + report["caveat"])
    return report


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-copilot", action="store_true")
    args = ap.parse_args()
    from ai_engine.evaluation.gap_eval import main_from_db as gap_eval
    from ai_engine.evaluation.retrieval_eval import evaluate_copilot, evaluate_retrieval
    from ai_engine.rag.providers import get_provider
    from ai_engine.retrieval.hybrid import retriever
    from ai_engine.risk_models.prioritization import train_and_evaluate
    from app.core.database import SessionLocal
    from app.models import ModelEvaluation, Regulation
    from app.services.index import build_index

    with SessionLocal() as db:
        db.query(ModelEvaluation).delete()
        db.commit()
        log("Training topic classifier…")
        r = train_topic_classifier(db)
        log(f"  {json.dumps(r['metrics'])}")

        log("Training experimental prioritisation model on synthetic data…")
        p = train_and_evaluate()
        _save(db, "prioritization", p, model_name=f"prioritization_{p['selected_model']}", version="0.1-experimental",
              task="finding_prioritisation", provenance="synthetic", artifact="data/models/prioritization_model.joblib")
        log(f"  selected={p['selected_model']} " + json.dumps({k: v.get('roc_auc') for k, v in p['results'].items()}))

        log("Building retrieval index…")
        build_index(db)
        key_by_reg = {reg.id: reg.key for reg in db.scalars(select(Regulation))}
        log("Evaluating retrieval…")
        rr = evaluate_retrieval(retriever, key_by_reg)
        _save(db, "retrieval", rr, model_name="hybrid_retriever(bm25+bge-small+ms-marco-MiniLM)", version="1.0", task="retrieval",
              provenance="developer_annotated")
        for k, v in rr["results"].items():
            log(f"  {k}: {v}")

        if not args.skip_copilot:
            prov = get_provider()
            log(f"Evaluating copilot (provider={prov.name})…")
            cr = evaluate_copilot(retriever, key_by_reg)
            _save(db, f"copilot_{prov.name}", cr, model_name=f"copilot[{prov.name}:{prov.model}]", version="1.0", task="copilot",
                  provenance="developer_annotated")
            log(f"  {cr['metrics']} modes={cr['modes']}")

        log("Evaluating gap engine against answer key…")
        g = gap_eval(db)
        _save(db, "gap_engine", g, model_name="gap_engine", version="gap-engine-1.3", task="gap_detection",
              provenance="synthetic_demo / developer_annotated")
        log(f"  {g['metrics']}")
    log("Done.")


if __name__ == "__main__":
    main()
