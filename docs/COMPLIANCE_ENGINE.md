# Compliance Gap Detection Engine

Implementation: `ai_engine/compliance_matching/{obligations,controls,evidence,matcher}.py` (methodology version
**gap-engine-1.3**), orchestration in `backend/app/services/assessments.py`, API under `/api/v1/assessments` and
`/api/v1/findings`.

The engine answers one question per obligation: **does the submitted documentation describe what this regulatory
requirement asks for?** It measures *documentary coverage*. It does not test whether controls operate effectively,
and it never certifies compliance.

## Workflow

```mermaid
flowchart TD
  A[Analyst selects regulations + policy documents] --> Q[Assessment queued · background thread]
  Q --> O[Load active assessable obligations<br/>from the obligation library]
  Q --> P[Load policy sections · injection-screened text]
  O --> M[Hybrid matching per obligation × section<br/>0.55 semantic + 0.25 lexical + 0.20 taxonomy]
  P --> M
  M --> R{Any section ≥ 0.33?}
  R -->|no, topic covered elsewhere in policies| NC[Non-Compliant]
  R -->|no, topic absent from all documents| IE[Insufficient Evidence]
  R -->|yes| EL[Check required control elements<br/>taxonomy regex → semantic sentence ≥ 0.75]
  EL --> S{coverage}
  S -->|all elements & best ≥ 0.55| C[Compliant]
  S -->|≥ 50% or best ≥ 0.55 or some elements| PC[Partially Compliant]
  S -->|none| NC
  C & PC & NC & IE --> RISK[L×I risk score + factors]
  RISK --> REC[Recommended action from taxonomy guidance<br/>basis labelled]
  REC --> LLMQ{LLM second opinion requested<br/>and high-risk gap?}
  LLMQ -->|yes| OP[Advisory opinion stored · status unchanged]
  LLMQ -->|no| F
  OP --> F[Finding · reviewer_status = pending]
  F --> REGU[Register entry: “&lt;status&gt; (pending review)”]
  F --> HR{Human reviewer}
  HR -->|approve| AP[status kept · register updated]
  HR -->|modify| MO[new status / risk · register updated]
  HR -->|reject, notes required| RJ[register unchanged]
  AP & MO --> ACT[Raise remediation task · add to risk register]
```

## Step by step

1. **Obligation extraction** (at ingestion time). Sentences with mandatory modality (*shall, must, is/are required
   to, shall not, may not…*) become obligations. Enumerated list items under a modal stem (e.g. CFR
   “The program must include: (i)…(iv)”) inherit the obligation with a `[Required under X]` prefix and confidence
   −0.1. Each obligation records subject, frequency, deadlines and thresholds (from NER) and its **required control
   elements** from the taxonomy (`data/taxonomy/regulatory_taxonomy.json`). Secondary topics contribute elements only
   if the topic's own keywords occur in the text (prevents “futures contracts” → outsourcing contract terms).
2. **Policy processing.** Uploads (PDF/DOCX/TXT/MD, size-limited, extension + magic-byte validated) are extracted,
   screened for prompt injection, segmented into sections, and declared controls are extracted
   (`controls.py`: owner, frequency, control type).
3. **Matching.** Semantic similarity (bge-small cosine), BM25-style lexical overlap and taxonomy-topic agreement
   are combined; the top sections are stored in `obligation_control_mappings` with every component score.
4. **Element coverage.** Each required element is searched in the relevant sections, first with the taxonomy's
   regex patterns, then with sentence-level semantic similarity at **cosine ≥ 0.75** (raised from 0.60 after all
   0.60–0.68 hits on the synthetic evaluation set proved false positives — e.g. a “36-hour notification” element
   wrongly matched to generic incident text).
5. **Status rules** (shown above). Every rule that fired is written to `rationale`.
6. **Confidence** reflects how decisive the evidence is for the assigned status (best match strength, element
   counts, whether embeddings were available) — not the probability that the institution is compliant.
7. **Risk.** Each finding receives inherent/residual L × I scores ([RISK_SCORING_METHODOLOGY](RISK_SCORING_METHODOLOGY.md)).
8. **Recommendations** come from the taxonomy's guidance for each missing element and are labelled
   `taxonomy_rule (general practice guidance)` — they are generic good practice, not organisation-specific advice.
9. **Score.** `overall_score` = mean of Compliant 1, Partially Compliant 0.5, Non-Compliant 0 over assessed
   findings (Insufficient Evidence excluded). `coverage` = share of obligations with any matched policy text.

## Statuses

| Status | Meaning |
|---|---|
| Compliant | All required elements documented with strong correspondence (documentary only) |
| Partially Compliant | Some elements missing or only moderate correspondence |
| Non-Compliant | Related policy text exists but the requirement's elements are not documented, or the topic is addressed but this obligation is not |
| Insufficient Evidence | No submitted document addresses the topic — the engine cannot assess |
| Not Assessed | Obligation tracked in the register but not yet assessed |

Example from the specification: a KYC policy that covers CDD but omits **periodic updation of KYC** for high-risk
customers is rated *Partially Compliant* with “periodic review/updation” listed as a missing element — exactly
the case built into the synthetic `meridian_kyc_policy`.

## Human review is mandatory

Findings start `reviewer_status = pending`. Only users with `findings:review` (CCO, administrator) can approve,
modify (choose a corrected status and optionally risk level) or reject (notes required). `ai_status` keeps the
engine's original output for audit. Register entries only take the reviewed status after approval/modification;
marking a register entry *Compliant* directly also requires `findings:review`. Every decision is in the activity log.

## Evaluation

`data/demo/ANSWER_KEY.json` lists, per synthetic policy, which elements are deliberately present or absent.
`ai_engine/evaluation/gap_eval.py` compares element coverage on tested pairs: precision 1.00, recall 1.00 on 25
tested pairs (7 TP, 0 FP, 0 FN, 18 TN). This is optimistic: the 0.75 threshold was calibrated on the same set,
and the set is small and synthetic. See [TESTING_REPORT](TESTING_REPORT.md).
