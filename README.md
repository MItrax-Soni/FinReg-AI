# FinReg AI — Regulatory Compliance & Risk Intelligence (US + India)

FinReg AI helps compliance, risk and audit teams at financial institutions keep track of regulatory change,
understand what regulations require, find gaps in internal policies, monitor obligations, and prepare audits.
It covers **United States** federal financial regulation (FinCEN, SEC, OCC, FDIC, FRB, CFPB, Treasury) and
**India** (RBI, SEBI; IRDAI, FIU-IND, NPCI and FINRA-style sources via manual upload).

> **Decision support only.** Nothing produced by FinReg AI is legal advice, regulator approval or a compliance
> certification. Every AI output carries its sources, its confidence and a request for qualified human review.

## The five engines

| Engine | What it does | Where |
|---|---|---|
| 1. Regulatory Intelligence | Ingests official sources (Federal Register API, eCFR API, RBI/SEBI RSS), versions regulation texts, detects clause-level changes, rates severity with transparent rules | `ai_engine/ingestion`, `ai_engine/change_detection`, `/regulatory` |
| 2. AI Regulation Copilot | Hybrid retrieval (BM25 + dense embeddings + optional cross-encoder) and grounded answers with validated `[S#]` citations; says “insufficient evidence” instead of guessing | `ai_engine/retrieval`, `ai_engine/rag`, `/copilot` |
| 3. Compliance Gap Detection | Extracts obligations from regulation text, matches them to policy sections, checks required control elements, assigns Compliant / Partially Compliant / Non-Compliant / Insufficient Evidence / Not Assessed, then routes every finding to human review | `ai_engine/compliance_matching`, `/assessments` |
| 4. Monitoring | Obligation register with owners, due dates, review cadence, evidence status, escalations, four-eyes task closure, n8n automation — never auto-resolves | `/obligations`, `automation/n8n` |
| 5. Audit & Risk Assistant | Risk = Likelihood × Impact (1–5), inherent and residual, configurable bands; audit checklists, evidence, findings; evidence-labelled recommendations | `ai_engine/risk_models`, `/risk`, `/audits` |

## Quick start (local, no Docker)

Requirements: Python 3.12+ (tested on 3.13), Node.js 20+ (tested on 22).

```bash
# 1. Backend + AI engine
python -m venv .venv
.venv/Scripts/activate            # Windows (Git Bash: source .venv/Scripts/activate); macOS/Linux: source .venv/bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-dev.txt
cp .env.example .env              # optional for local dev; defaults use SQLite at data/finreg.db

# 2. Seed the synthetic demo organisations (loads the official-source corpus snapshots,
#    syncs live official feeds, runs demo assessments, builds the search index; ~5 min on CPU)
python scripts/seed_demo.py --reset          # add --no-sync to skip live feeds (offline)

# 3. Run the API
cd backend && uvicorn app.main:app --port 8000      # docs at http://127.0.0.1:8000/api/docs

# 4. Run the web app (separate terminal)
cd frontend && npm install && npm run dev            # http://localhost:3000
```

### Demo accounts (synthetic organisations only)

All demo users share the password **`FinReg-Demo-2026!`** (override with `DEMO_PASSWORD` before seeding).
The login page lists them. Examples:

| Organisation (synthetic) | User | Role |
|---|---|---|
| Meridian Global Bank (IN + US) | `cco@meridianbank.example.com` | Chief Compliance Officer |
| | `compliance.analyst@meridianbank.example.com` | Compliance Analyst |
| | `risk.manager@meridianbank.example.com` | Risk Manager |
| | `internal.auditor@meridianbank.example.com` | Internal Auditor |
| | `admin@meridianbank.example.com` | Administrator |
| | `viewer@meridianbank.example.com` | Viewer |
| Kestrel Securities LLC (US) | `cco@kestrelsec.example.com`, … | |

These organisations, their policies, owners, due dates, approvals and audit records are **synthetic demo data**
and are labelled as such everywhere in the UI and in reports. Regulation texts and regulatory updates come from
official sources and are labelled with their provenance.

### Optional: an LLM provider

The platform is fully functional without any paid API (the Copilot then runs in *extractive* mode: it quotes the
best-supported retrieved clauses). To enable generative answers with Claude:

```bash
ant auth login   # or set ANTHROPIC_API_KEY in .env
# with `ant auth login` credentials, also set LLM_PROVIDER=anthropic
```

`GEMINI_API_KEY` is also supported. Keys are read only by the backend from environment variables and are never
sent to the browser.

### Docker (PostgreSQL + pgvector + n8n)

```bash
cp .env.example .env     # set POSTGRES_PASSWORD, APP_DB_PASSWORD, JWT_SECRET, SERVICE_TOKEN
docker compose up -d --build
docker compose --profile seed run --rm seed
```

See [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md).

## Train and evaluate the models

```bash
python scripts/train_and_evaluate.py
```

This runs the topic-classifier experiment (with a deployment gate), the experimental finding-prioritisation model
(synthetic data), retrieval evaluation, Copilot evaluation and the gap-engine evaluation against the answer key.
Results are written to `data/models/evaluations/` and shown under **Administration → Model evaluations**.
Honest results, including what did **not** work, are in [docs/TESTING_REPORT.md](docs/TESTING_REPORT.md).

## Tests

```bash
python -m pytest                       # unit + integration (SQLite)
TEST_PG_APP_URL=postgresql+psycopg://finreg_app:...@localhost:5432/finreg python -m pytest backend/tests/integration/test_rls_postgres.py
cd frontend && npm run build           # type-check + production build
```

## Repository layout

```
ai_engine/          ingestion, preprocessing, classification, embeddings, change detection, retrieval, RAG,
                    compliance matching, risk models, evaluation (plain Python library)
backend/app/        FastAPI application: API routers, services, models, security, integrations
backend/tests/      unit and integration tests
database/migrations Alembic migrations (schema, PostgreSQL row-level security, pgvector)
frontend/           Next.js 16 / React 19 / Tailwind 4 web application
automation/n8n/     n8n workflow exports
data/corpus/        official-source regulation snapshots used to seed the library
data/demo/          synthetic demo policies + answer key
data/evaluation/    retrieval gold set
docs/               architecture, methodology, security, API, deployment, testing docs
scripts/            seeding, corpus fetching, demo document generation, training/evaluation
```

## Documentation

[System architecture](docs/SYSTEM_ARCHITECTURE.md) · [Database schema](docs/DATABASE_SCHEMA.md) ·
[AI/ML architecture](docs/AI_ML_ARCHITECTURE.md) · [Regulatory data sources](docs/REGULATORY_DATA_SOURCES.md) ·
[RAG pipeline](docs/RAG_PIPELINE.md) · [Compliance engine](docs/COMPLIANCE_ENGINE.md) ·
[Risk scoring methodology](docs/RISK_SCORING_METHODOLOGY.md) · [Security & governance](docs/SECURITY_AND_GOVERNANCE.md) ·
[API documentation](docs/API_DOCUMENTATION.md) · [Deployment guide](docs/DEPLOYMENT_GUIDE.md) ·
[Testing report](docs/TESTING_REPORT.md) · [Development roadmap](docs/DEVELOPMENT_ROADMAP.md)

## License

MIT — see [LICENSE](LICENSE). Regulatory texts remain subject to their publishers’ terms; US federal texts are
public domain; Indian regulator texts are reproduced from official sources for research and compliance use with
attribution and links to the originals.
