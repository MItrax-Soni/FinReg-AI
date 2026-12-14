# Risk Scoring Methodology

Implementation: `ai_engine/risk_models/scoring.py` (rules), `backend/app/services/risk.py`, API `/api/v1/risks`.
This is a **configurable project methodology**, not a regulator-prescribed formula.

## Inherent and residual risk

* Likelihood **L** ∈ 1–5, Impact **I** ∈ 1–5. **Inherent score = L × I** (1–25).
* Control effectiveness **CE** ∈ [0, 1].
* Residual likelihood **L′ = L − (L − 1) × CE × w_L**, residual impact **I′ = I − (I − 1) × CE × w_I**, each
  rounded and clamped to 1–5. Defaults: w_L = 0.8, w_I = 0.3 (controls mostly reduce likelihood).
* **Residual score = L′ × I′.**

| Band (default) | Score |
|---|---|
| Low | 1–4 |
| Moderate | 5–9 |
| High | 10–15 |
| Critical | 16–25 |

Bands and weights are editable per organisation (*Risk Intelligence → Methodology & configuration*, permission
`risk_config:manage`). The configuration is validated (descending band starts, lowest band starts at 1, weights in
[0,1]); on save every open risk is re-scored and its previous scores are appended to `history` with who and when.

## Risk of a compliance finding

| Input | Rule |
|---|---|
| Base likelihood from status | Non-Compliant 4 · Partially Compliant 3 · Insufficient Evidence 3 · Not Assessed 2 · Compliant 1 |
| Missing elements | +0.5 likelihood per missing element (max +1.5), then rounded |
| Impact | Criticality (1–5) of the obligation's primary topic in the taxonomy (e.g. KYC/AML 5) |
| Control effectiveness | Documentary only: `best match − 0.2`, capped at 60%; 0 for Non-Compliant / Insufficient Evidence |
| Category | Topic → category map (AML/KYC, Cybersecurity, Data Privacy, Third-Party, Regulatory, Operational, Financial) |

Each input is stored in `explanation.factors` and displayed with the score.

```mermaid
flowchart LR
  F[Finding status + missing elements] --> L[Likelihood 1–5]
  T[Topic criticality] --> I[Impact 1–5]
  M[Documented control strength] --> CE[Control effectiveness ≤ 60%]
  L --> IN[Inherent = L × I → band]
  I --> IN
  IN --> RES[Residual = L′ × I′ → band]
  CE --> RES
  RES --> RR[(Risk register · heatmaps)]
  U[Risk manager adjusts L, I, CE<br/>with rationale] --> RES
  RR --> ACC{Accept risk?}
  ACC -->|rationale required| A[accepted]
  RR --> MIT[mitigating → closed]
```

## Manual risks and changes

Risk managers can create risks directly (analyst judgement recorded as a factor) and change L, I, CE, owner,
status (open / mitigating / accepted / closed) and mitigation. Accepting a risk requires a rationale. Every change
is logged and score changes are kept in the risk's history.

## Prioritisation model (experimental)

A supervised model ranking findings by likelihood of becoming a material issue was trained and cross-validated on
**synthetic data only** (4,000 samples; logistic regression ROC AUC 0.865 vs. rule baseline 0.801). It is shown on
*Risk Intelligence → Prioritisation model* with its generating process and permutation importances, and is **not**
used to rank real findings. Production priority = residual L × I score.

## Heatmaps

5×5 grids of open risks by (L, I) for inherent and (L′, I′) for residual risk; each cell is tinted by the band of
L × I and labelled with its count, plus a per-category table of average inherent vs. residual scores.
