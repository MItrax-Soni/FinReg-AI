# Testing Report

Results from runs made on **2026-12-14** on a Windows 11 development machine (Python 3.13, Node 22,
Next.js 16.5.1). Everything below was actually executed. Where something was not tested, this
report says so. Raw evaluation outputs are in [`data/models/evaluations/`](../data/models/evaluations/).

## 1. Summary

| Area | Command | Result |
|---|---|---|
| Backend unit tests | `python -m pytest backend/tests/unit` | **57 passed** (43 engine, 14 upload validation) |
| Backend integration tests (SQLite) | `python -m pytest backend/tests/integration` | **29 passed** |
| PostgreSQL row-level security | `TEST_PG_APP_URL=… pytest backend/tests/integration/test_rls_postgres.py` | **3 passed** in an earlier run against `pgvector/pgvector:pg17` as `finreg_app` (see §4). Skipped in the final full run because Docker was no longer running |
| Full suite (final run) | `python -m pytest` | **86 passed, 3 skipped** (the RLS tests, `TEST_PG_APP_URL` not set) |
| Frontend lint | `npx eslint src` | **0 errors, 0 warnings** |
| Frontend production build | `npm run build` | **Passed**: TypeScript check and 16 routes generated |
| End-to-end smoke test | HTTP client → Next.js standalone server → FastAPI → seeded SQLite | **57 / 57 checks passed** (§5) |
| Docker Compose | `docker compose --profile seed config` | **Valid** (6 services). The full stack was **not** started with Compose in this run |
| Demo seed (with live feed sync) | `python scripts/seed_demo.py --reset` | **Completed** in 2,033 s. 8 of 9 live sources synced; SEBI failed (§6) |

## 2. What the automated tests cover

**Unit (`backend/tests/unit/test_engine.py`, 43 tests)**
- Extraction:
  - TXT, DOCX round-trip and PDF text layer.
  - Signature checks: a renamed executable is rejected as `.pdf`, and binary content is rejected as `.txt`.
- Segmentation:
  - CFR nested and inline-heading markers.
  - RBI numbered clauses with dotted sub-items.
  - Policy sections.
  - Sentence splitting that keeps citations intact.
- Classification and change detection:
  - Named-entity extraction and keyword topics.
  - Severity rules: a final rule effective soon rates High or Critical, and a notice rates Low.
  - Version comparison detects a changed threshold and an added clause, and identical versions rate Informational.
- Retrieval: BM25 ranking, citation-aware tokenisation and comparative-query analysis.
- Risk scoring:
  - Bands.
  - Residual risk falls as controls improve.
  - Inputs are clamped.
  - Configuration is validated.
  - Finding scores are monotonic in status.
- Obligations:
  - A modal clause yields an obligation; a definition does not.
  - List items inherit their parent's duty.
  - Secondary-topic elements need topic vocabulary.
- Gap matching:
  - A KYC policy missing periodic review is Partially Compliant.
  - No documents gives Insufficient Evidence.
  - An unrelated policy is not rated Compliant.
- Safety:
  - Injection is detected and neutralised.
  - Benign regulatory text is not flagged.
  - Tag break-out is escaped.
  - Quotes are verified against their source.
  - Fabricated source IDs are rejected.

**Unit (`backend/tests/unit/test_uploads.py`, 14 tests)**
- The upload allow-list.
- Empty-file and size limits.
- Magic-byte checks for PDF, DOCX, XLSX, PNG and JPEG.
- Rejection of NUL bytes in text types.

**Integration (`backend/tests/integration/test_api.py`, 29 tests, FastAPI `TestClient` on a temporary SQLite database)**
- **Authentication:**
  - Health endpoint responds.
  - Unauthenticated requests get 401.
  - Wrong-password and unknown-user errors are identical.
  - Accounts lock after repeated failures (423).
  - Logout revokes the token, and tampered JWTs are rejected.
  - Validation errors do not echo the password.
- **CSRF:**
  - Cookie-authenticated mutations need `X-Requested-With: FinRegAI`.
  - Login needs the header too (login-CSRF protection added in this run).
- **Security headers** are present.
- **Regulations and ingestion:**
  - List, detail and version comparison.
  - Viewers cannot ingest.
  - Manual sources cannot be "synced".
- **Copilot:**
  - Answers cite only retrieved sources.
  - Out-of-scope questions return insufficient evidence.
  - Injection in a question is flagged.
  - Conversations are private to their user.
- **Uploads:**
  - Disallowed extensions and spoofed PDFs are rejected.
  - Viewers cannot upload.
  - Injection text in a document is flagged.
- **Full workflow (one test):**
  - Upload a policy, run an assessment and get findings with valid statuses, all pending review and with regulatory references.
  - Review: viewers get 403, and rejecting a finding requires notes.
  - Create a risk from a finding, with inherent score 1–25 and a valid residual rating.
  - Create a remediation task. Completion requires `pending_verification` first, the assignee cannot verify their own task, and a different user can.
  - **Organisation isolation:** a user in another org gets 404 on every record created above. They cannot review, modify or delete those records, cannot see them in lists, cannot assess another org's document, and cannot assign another org's users.
  - Documents referenced by findings cannot be deleted (409).
- **Reports:**
  - PDF, CSV and XLSX are generated and downloaded.
  - Another org gets 404, and a viewer without report permission gets 403.
- **Configuration and simulation:**
  - The risk configuration is validated.
  - Simulations are labelled hypothetical.
- **Automation and admin:**
  - n8n endpoints reject anonymous calls and user JWTs, and accept the service token.
  - Only administrators manage users.
  - The activity log records actions and is scoped to the org.
  - System status reports real state.

**PostgreSQL RLS (`test_rls_postgres.py`, 3 tests)**
- The application role is not a superuser.
- With org A's context set, org B's policy documents and findings are invisible, and UPDATEs affect no rows.
- Inserting a row for another org fails.

Some behaviours are enforced in code but have **no dedicated automated test**:
- Marking a register entry Compliant requires reviewer permission.
- Accepting a risk requires a rationale.
- The deadline scan escalates but never auto-resolves.
- Regulatory-update review tasks are created.

## 3. Model and pipeline evaluation

Commands: `python scripts/train_and_evaluate.py`. The gap and Copilot evaluations run after seeding. Output files are in `data/models/evaluations/`.

### 3.1 Retrieval: 32 developer-written queries, regulation-level relevance

| Method | Recall@1 | Recall@3 | MRR@10 | nDCG@10 | ms / query |
|---|---|---|---|---|---|
| BM25 only | 0.938 | 1.000 | 0.969 | 0.961 | 2.2 |
| Dense only (bge-small-en-v1.5) | 1.000 | 1.000 | 1.000 | 0.981 | 33.2 |
| Hybrid (BM25 + dense, RRF) | 1.000 | 1.000 | 1.000 | 0.981 | 34.6 |
| Hybrid + cross-encoder rerank | 1.000 | 1.000 | 1.000 | 0.980 | 1,313 |

Hybrid without reranking is the default. Reranking added about 1.3 s per query with no measurable gain on this set.

**Caveats:**
- The query set is small and written by the developer.
- Relevance is judged at regulation level, not clause level.
- Near-ceiling scores mean the set is too easy to separate the methods, not that retrieval is solved.

### 3.2 Copilot (extractive mode): 32 answerable and 5 unanswerable questions

| Metric | Value |
|---|---|
| Citation validity (every `[S#]` resolves, and quoted text is present in the source) | 1.000 |
| Expected regulation cited | 0.969 |
| Mean groundedness (key points supported by a cited source) | 0.969 |
| False "insufficient evidence" on answerable questions | 0.031 (1 of 32) |
| Unanswerable questions correctly flagged | 1.000 (5 of 5) |

"Expected regulation cited" checks that the right regulation was cited. It does **not** check that the answer is correct. Generative (LLM) mode was not evaluated, because no API key was configured for this run.

### 3.3 Compliance gap detection: element level, 25 labelled document × element pairs

Precision **1.00**, recall **1.00**, F1 **1.00** (TP 7, FP 0, FN 0, TN 18). Another 9 pairs could not be scored because the engine returned no decision for them.

**Caveat:** the coverage threshold was calibrated on these same 25 pairs, and the demo policies were written for this project. Treat this as a regression check, not an estimate of real-world accuracy.

### 3.4 Topic classifier: not deployed

| Method | Macro-F1 | Accuracy |
|---|---|---|
| Supervised TF-IDF + logistic regression | 0.070 | 0.108 |
| Keyword taxonomy (deployed) | 0.382 | 0.364 |
| Embedding zero-shot | 0.345 | 0.406 |

The data was 1,627 clauses from 28 regulations, evaluated with `GroupKFold(5)` grouped by regulation so that no regulation's clauses appear in both training and test folds. The supervised model is far below the keyword baseline on unseen regulations, so the deployment rule ("deploy only if macro-F1 ≥ keyword baseline") kept it out. The labels are weak: each comes from the regulation's primary topic.

### 3.5 Finding prioritisation: synthetic data

Data: 4,000 samples, 5-fold CV, positive rate 29.6%.

| Model | ROC-AUC (mean ± sd) |
|---|---|
| Logistic regression (selected) | 0.865 ± 0.027 |
| Gradient boosting | 0.858 |
| Random forest | 0.857 |
| XGBoost | 0.855 |
| Rule baseline | 0.801 |

**The data is synthetic.** It was generated from the documented logit in `prioritization.json`. The metrics show the pipeline works and can recover a known signal. They say nothing about real escalation outcomes. The UI labels this model as synthetic-trained.

## 4. PostgreSQL / pgvector

- **Setup:** a `pgvector/pgvector:pg17` container on port 55432. Migrations ran with `alembic upgrade head` as the owner role, and the application connected as `finreg_app` (NOSUPERUSER, NOBYPASSRLS).
- **Results:** a full seed took 447 s with the pgvector backend, and the 3 RLS tests passed.
- **Manual cross-org checks:** querying through the API as an org-1 user returned no org-2 rows.
- **Not repeated at the end:** these PostgreSQL runs happened earlier in the session. They were not repeated after the final code changes because the Docker daemon had stopped. None of those changes touch the migrations or RLS policies.
- **Superuser bypass:** RLS is only enforced when the app connects as the non-superuser role. A superuser connection bypasses it by PostgreSQL design, and the RLS test file asserts the role is not a superuser.

## 5. End-to-end smoke test

The test drove the production frontend (`.next/standalone/server.js`) with its `/api/*` proxy pointed at the API (`uvicorn`) running on the seeded database. All requests went through the frontend proxy, as a browser's would.

| Check group | Count | Result |
|---|---|---|
| Pages return 200 (login, Command Center, Regulatory, Copilot, Assessments, Obligations, Risk, Audits, Documents, Analytics, Admin, Settings) | 12 | Pass |
| `/auth/me` without session → 401; login without CSRF header → 403; wrong password → 401 | 3 | Pass |
| Login sets the httpOnly `finreg_session` cookie | 1 | Pass |
| Authenticated GETs across all modules (dashboard, regulations, updates, taxonomy, sources/jobs, Copilot, assessments, findings, register, tasks, risks/heatmap/config/model, audits, audit assistant, evidence, policies, reports, simulations, notifications, admin, search) | 36 | Pass |
| Copilot question answered with 4 citations (~5–9 s including model warm-up) | 1 | Pass |
| Generate a CSV risk-assessment report and download it | 2 | Pass |
| Logout, after which the session is rejected | 2 | Pass |

The API log for the run had no passwords, JWTs or session cookies in it.

Two issues were found and fixed during this run:
1. Login accepted requests without the CSRF header, contrary to the security documentation. The header is now required, and a test was added.
2. The smoke script itself used a wrong report-type name. The API correctly returned 400; the code was not at fault.

## 6. Live data sources (seed run, 2026-12-14)

| Source | Result |
|---|---|
| Federal Register: FinCEN, SEC, CFPB, OCC, FDIC, FRB, Treasury | Success (10 / 100 / 17 / 21 / 39 / 99 / 100 documents found) |
| RBI notifications | Success (20 found) |
| SEBI | **Failed**: TLS handshake timed out after 4 attempts. Recorded as a failed sync job and shown in the Regulatory → Sources UI with a retry button |

Live results depend on network conditions and the sites' availability at the time. The bundled corpus in `data/corpus/` is labelled with its retrieval provenance and does not depend on these feeds.

## 7. Demo assessments (seeded, extractive mode)

| Assessment | Score | Findings |
|---|---|---|
| KYC / CDD (RBI KYC Directions and FinCEN CIP/CDD) | 76.6 | 86 C · 50 PC · 9 NC |
| AML program (Bank Secrecy Act) | 83.3 | 19 C · 7 PC · 1 NC |
| Cyber incident notification and information security | 31.2 | 5 PC · 3 NC |
| Outsourcing (RBI Directions) | 69.0 | 56 C · 37 PC · 15 NC · 1 IE |
| Digital lending (RBI 2025 Directions) | 11.8 | 8 PC · 26 NC · 9 IE |
| Regulation S-P and identity theft red flags | 43.8 | 5 C · 4 PC · 7 NC · 2 IE |
| Books and records (Rule 17a-4) | 83.3 | 20 C · 5 PC · 2 NC |

C = Compliant, PC = Partially Compliant, NC = Non-Compliant, IE = Insufficient Evidence. These are AI findings pending human review. They are not compliance determinations.

## 8. Not tested

- **Browser automation:** no Playwright or Cypress tests. The UI was checked through the production build, type-checking, lint and HTTP-level page rendering, not by clicking through it in a browser. Interactive flows such as modals, charts and file pickers have not been exercised automatically.
- **Accessibility audit:** no axe or Lighthouse run.
- **Docker Compose stack:** the configuration validates, but `docker compose up` (with the API and web images built) was not run end to end.
- **n8n workflows:** the four workflow JSON files were not imported into a running n8n instance. The endpoints they call are covered by integration tests.
- **Generative LLM mode:** the Anthropic provider was not exercised, because no credentials were configured. The system's fallback to extractive mode was tested.
- **Load and performance:** not tested. The rate limiter is in-process, single instance only.
- **OCR for scanned PDFs:** not available. Such files are reported as "no text could be extracted".

## 9. Reproducing

```bash
# backend tests
python -m pytest                      # unit + integration (SQLite)
TEST_PG_APP_URL=postgresql+psycopg://finreg_app:<pw>@localhost:5432/finreg \
  python -m pytest backend/tests/integration/test_rls_postgres.py

# model evaluation
python scripts/train_and_evaluate.py

# frontend
cd frontend && npx eslint src && npm run build
```
