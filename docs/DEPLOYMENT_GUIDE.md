# Deployment Guide

## Option A — Docker Compose (PostgreSQL + pgvector, API, web, n8n)

```bash
cp .env.example .env
# Required: POSTGRES_PASSWORD, APP_DB_PASSWORD, JWT_SECRET (>= 32 chars), SERVICE_TOKEN (for n8n)
# Optional: ANTHROPIC_API_KEY or GEMINI_API_KEY, N8N_WEBHOOK_URL=http://n8n:5678/webhook/finreg-events
docker compose up -d --build
docker compose --profile seed run --rm seed      # optional synthetic demo data (~5–10 min on CPU)
```

| Service | Purpose | Port |
|---|---|---|
| `db` | `pgvector/pgvector:pg17`; init script creates the least-privilege `finreg_app` role | internal |
| `migrate` | `alembic upgrade head` **as the owner role** (tables, RLS policies, `vector` extension), then exits | — |
| `api` | FastAPI on uvicorn, connects **as `finreg_app`** so RLS applies | 8000 |
| `seed` | (profile `seed`) loads corpus snapshots, synthetic orgs, assessments, live feed sync, index | — |
| `web` | Next.js standalone server; `/api/*` rewritten to `http://api:8000` (baked at build time) | 3000 |
| `n8n` | workflow automation; import `automation/n8n/*.json` | 5678 |

Persistent volumes: `pgdata`, `appdata` (uploads), `reports`, `models`, `hfcache` (embedding/reranker models
downloaded on first use, ~200 MB), `n8ndata`.

The first API start downloads `BAAI/bge-small-en-v1.5` and the cross-encoder from Hugging Face and builds the
search index in the background; the Copilot returns 503 until the index is ready (visible under
*Administration → System status*).

## Option B — Local development

See the [README](../README.md#quick-start-local-no-docker). SQLite at `data/finreg.db`, no RLS (application-layer
isolation only).

To develop against PostgreSQL locally:

```bash
docker run -d --name finreg_pg -p 5432:5432 -e POSTGRES_DB=finreg -e POSTGRES_USER=finreg \
  -e POSTGRES_PASSWORD=owner_pw -e APP_DB_PASSWORD=app_pw \
  -v "$PWD/docker/postgres/10_app_role.sh:/docker-entrypoint-initdb.d/10_app_role.sh:ro" pgvector/pgvector:pg17
DATABASE_URL=postgresql+psycopg://finreg:owner_pw@localhost:5432/finreg alembic -c backend/alembic.ini upgrade head
export DATABASE_URL=postgresql+psycopg://finreg_app:app_pw@localhost:5432/finreg
python scripts/seed_demo.py && (cd backend && uvicorn app.main:app --port 8000)
```

## Production checklist

* [ ] `ENVIRONMENT=production`, strong `JWT_SECRET`, `COOKIE_SECURE=true`, HTTPS termination in front of `web`.
* [ ] API uses `finreg_app` (non-superuser) — otherwise RLS is bypassed. Migrations use the owner role.
* [ ] `CORS_ORIGINS` set to the real web origin.
* [ ] Do **not** run the demo seed; create the first administrator with a one-off script or SQL, then manage users in
      the UI. Remove demo accounts if they were seeded.
* [ ] One scheduler: keep `SCHEDULER_ENABLED=true` on a single API replica (or disable it and drive syncs/scans
      from n8n). With several replicas, move rate limiting and token revocation to a shared store.
* [ ] Persistent, backed-up storage for `data/uploads` and `data/reports`; database backups (PITR).
* [ ] Egress allowed to `federalregister.gov`, `ecfr.gov`, `rbi.org.in`, `sebi.gov.in`, `huggingface.co` (first run),
      and the LLM provider if enabled.
* [ ] `SERVICE_TOKEN` set and shared only with n8n; n8n credentials (Slack/e-mail) configured inside n8n.
* [ ] Review `RATE_LIMIT_PER_MINUTE`, `MAX_UPLOAD_MB`, `ACCESS_TOKEN_MINUTES`.
* [ ] Optional: `python scripts/train_and_evaluate.py` to record evaluations for the deployment.

## Upgrades

```bash
git pull
docker compose build && docker compose run --rm migrate && docker compose up -d
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Copilot says the index is being built | first start or after re-index; wait for *System status → Retrieval index: ready* |
| A source shows *failed* | see the job error on *Regulatory Intelligence → Sources & ingestion*; retry; check egress / rate limits |
| Users see other organisations' data in SQL tools | you are connected as a superuser — RLS does not apply to superusers |
| `403 CSRF` from scripts | send `X-Requested-With: FinRegAI` or use a Bearer token |
| Copilot answers are extractive | no LLM credentials configured — expected and supported |
