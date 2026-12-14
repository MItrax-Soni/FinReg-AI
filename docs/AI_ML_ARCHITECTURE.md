# AI / ML Architecture

The AI layer is the `ai_engine` package: a plain Python library with no web or database dependency, so every
component can be unit-tested and evaluated offline. It is deliberately **hybrid** — transparent rules where an
auditor must be able to reproduce the result, learned models where they measurably help, and an optional LLM only
for language generation on top of retrieved evidence.

| Component | Technique | Model / artifact | Status |
|---|---|---|---|
| Text extraction | PyMuPDF (PDF), python-docx (DOCX), BeautifulSoup/lxml (HTML), plain text | — | production |
| Clause segmentation | Rule-based parser for CFR paragraph hierarchy `(a)(1)(i)(A)`, RBI/SEBI numbering (`3.`, `3.1`, `(a)`, `i.`), headings | — | production |
| Regulatory NER | Deterministic recogniser: authorities, regulated-entity classes, citations, Acts, monetary thresholds, durations/deadlines, dates, obligation modality | Optional transformer NER (`NER_TRANSFORMER_MODEL`, off by default) | production |
| Topic classification | Weighted ensemble: taxonomy keyword patterns (0.4) + embedding zero-shot similarity to topic descriptions (0.3) + supervised TF-IDF/LR (0.3, **only if it passes its deployment gate**) | `BAAI/bge-small-en-v1.5` | keyword + embedding in production; supervised model **not deployed** (see below) |
| Severity classification | Transparent additive rules (document type, high-impact topic, keyword boosts, effective-date proximity, amends a tracked regulation) → Critical/High/Medium/Low/Informational with every factor stored | `DEFAULT_SEVERITY_CONFIG` | production |
| Change detection | Clause alignment by reference + text similarity, word-level diff (`difflib`), change signals (threshold change, date change, obligation strengthened/weakened), severity rules | — | production |
| Embeddings | Sentence embeddings, 384-d, normalised; query instruction prefix for retrieval | `BAAI/bge-small-en-v1.5` | production (falls back to BM25-only if unavailable) |
| Retrieval | BM25 + dense cosine, reciprocal-rank fusion (k = 60), metadata filters, jurisdiction-balanced search for comparative questions, cross-encoder reranking | `cross-encoder/ms-marco-MiniLM-L6-v2` | production |
| Answer generation | Anthropic (`claude-opus-5-5`, adaptive thinking, structured JSON output, server-side refusal fallback) or Gemini; **extractive** mode needs no LLM | provider abstraction | optional |
| Citation validation | Source-id existence, quote verification, lexical + embedding support score per key point → supported / weak / uncited; groundedness metric | — | production |
| Obligation extraction | Modal-verb sentence detection (shall/must/is required to…), list-stem inheritance for enumerated items, subject/action/frequency/deadline/threshold parsing, taxonomy control elements | `data/taxonomy/regulatory_taxonomy.json` | production |
| Policy ↔ obligation matching | Hybrid score = 0.55·semantic + 0.25·lexical + 0.20·taxonomy (lexical-only fallback 0.6/0.4); element coverage via taxonomy patterns, semantic sentence fallback at cosine ≥ 0.75 | — | production |
| Risk scoring | Likelihood × Impact with configurable bands and control-effectiveness residual | `DEFAULT_RISK_CONFIG` | production |
| Finding prioritisation | Logistic regression / random forest / gradient boosting / XGBoost compared by CV | trained on **synthetic** data | experimental, shown for transparency, **not used to rank live findings** |

## Data flow

```mermaid
flowchart LR
  SRC[Official text<br/>eCFR · Federal Register · RBI · SEBI] --> EX[extract] --> SEG[segment into clauses]
  SEG --> NER[regulatory NER]
  SEG --> TOP[topic ensemble]
  SEG --> OBL[obligation extraction]
  SEG --> EMB[bge-small embeddings]
  EMB --> IDX[(BM25 + vector index)]
  NER --> META[regulation metadata]
  TOP --> META
  OBL --> LIB[(obligation library)]
  POL[Policy upload] --> PEX[extract + injection screening] --> PSEG[sections + controls]
  PSEG --> MATCH[hybrid matcher]
  LIB --> MATCH --> FIND[findings + L×I risk]
  IDX --> RET[hybrid retrieval + rerank] --> GEN[LLM or extractive] --> VAL[citation validation] --> ANS[cited answer]
```

## What was trained, and what was not

* **Topic classifier (supervised TF-IDF + logistic regression).** Trained on 1,627 clauses from 28 regulations with
  distant labels (each clause inherits its regulation's curated category) and evaluated with `GroupKFold` by
  regulation so no regulation appears in both train and test folds. Result: macro-F1 **0.070** versus **0.382**
  for the keyword baseline and **0.345** for embedding zero-shot. The deployment gate (“deploy only if grouped-CV
  macro-F1 ≥ keyword baseline”) rejected it, the artifact was deleted, and production uses the keyword +
  embedding ensemble. The failure is expected with 28 documents and several classes backed by 1–3 regulations; it
  is reported, not hidden.
* **Finding prioritisation.** No real labelled outcomes exist (whether a gap later became a material issue), so
  the model is trained on 4,000 **synthetic** findings from a documented generating process. Logistic regression
  was selected (ROC AUC 0.865 ± 0.027 vs. rule baseline 0.801). This measures recovery of the synthetic process,
  not real-world accuracy, so production prioritisation stays on the transparent L × I score.
* **Embeddings, reranker, LLMs** are pre-trained models used as-is; no fine-tuning was performed.

All runs are reproducible with `python scripts/train_and_evaluate.py` and are recorded in `model_evaluations`.
Numbers and caveats: [TESTING_REPORT](TESTING_REPORT.md).

## LLM usage policy

* LLMs never decide compliance status, risk ratings or closure. In assessments an LLM can add an *advisory second
  opinion* on high-risk gaps; the rule-based status stands until a human reviewer decides.
* Copilot prompts wrap every retrieved clause in delimited `<source id="S#">` blocks, state that sources are data
  and not instructions, neutralise injection patterns first, and request a JSON schema with key points that cite
  source ids. Citations are then validated; unsupported points are flagged in the UI.
* If the provider errors or refuses, the answer falls back to extractive mode and the UI says so.
* Model ids and effort level are configuration (`ANTHROPIC_MODEL`, `ANTHROPIC_EFFORT`); credentials come only from
  the server environment (`ANTHROPIC_API_KEY`, or an `ant auth login` profile with `LLM_PROVIDER=anthropic`).
