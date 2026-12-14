# System Architecture

FinReg AI is a **modular monolith**: one FastAPI service that imports a plain-Python AI library (`ai_engine`),
a Next.js web application, one relational database (SQLite for development and tests, PostgreSQL + pgvector in
deployment), and optional n8n for workflow automation. There is no separate model server: embedding, reranking,
classification and scoring run in-process on CPU; generative LLM calls (Anthropic or Gemini) are optional.

## Component diagram

```mermaid
flowchart LR
  subgraph Browser
    UI[Next.js 16 / React 19 app<br/>SWR · Recharts · Tailwind 4]
  end
  subgraph Web["Next.js server"]
    RW["/api/* rewrite (first-party cookie,<br/>no API URL or key in browser code)"]
  end
  subgraph API["FastAPI service (backend/app)"]
    MW[Middleware: request id · CSRF · rate limit · CORS]
    R[Routers /api/v1/*]
    SVC[Services: regulatory · ingestion · assessments ·<br/>risk · monitoring · audit assistant · reports · simulation]
    SCH[In-process scheduler<br/>feed sync · deadline scan]
  end
  subgraph ENG["ai_engine (library)"]
    ING[ingestion: Federal Register · eCFR · RBI · SEBI]
    PRE[preprocessing: extract · segment · NER]
    CLS[classification: taxonomy · topics · severity]
    EMB[embeddings: bge-small-en-v1.5]
    CHG[change_detection: clause diff]
    RET[retrieval: BM25 + dense + RRF + cross-encoder]
    RAG[rag: safety · providers · citations · copilot]
    CM[compliance_matching: obligations · controls · matcher]
    RISK[risk_models: L×I scoring · prioritisation experiment]
  end
  DB[(PostgreSQL 17 + pgvector<br/>RLS on tenant tables)]
  FS[(File storage<br/>uploads · reports)]
  LLM[[Optional LLM:<br/>Anthropic / Gemini]]
  SRC[[Official sources:<br/>federalregister.gov · ecfr.gov ·<br/>rbi.org.in RSS · sebi.gov.in RSS]]
  N8N[n8n workflows]

  UI --> RW --> MW --> R --> SVC
  SVC --> ENG
  SVC --> DB
  SVC --> FS
  SCH --> SVC
  ING --> SRC
  RAG -.optional.-> LLM
  N8N -- X-Service-Token --> R
  SVC -- events webhook --> N8N
```

## Request path and trust boundaries

1. The browser only talks to the Next.js origin. `/api/*` is rewritten server-side to the FastAPI service
   (`BACKEND_URL`, fixed at build time). The session JWT travels in an `httpOnly`, `SameSite=Lax` cookie.
2. FastAPI middleware assigns a request id, enforces CSRF (`X-Requested-With: FinRegAI` on mutating cookie-authenticated
   requests), rate-limits per client (with a stricter limit on the Copilot and audit-assistant routes), and applies CORS.
3. Each router declares the permission it needs (`require("findings:review")`, …). Tenant data is loaded through
   `scoped()` / `get_owned()` which filter by the caller's organisation (cross-organisation ids return 404).
4. On PostgreSQL the session sets `app.current_org_id`; row-level security policies on 20 tenant tables enforce the
   same isolation in the database. The setting is cleared when the connection returns to the pool.
5. Uploaded documents and retrieved regulatory text are treated as untrusted data: injection patterns are
   neutralised before any LLM sees them and content is wrapped in delimited blocks with an instruction that it is data.

## Modules

| Path | Responsibility |
|---|---|
| `backend/app/core` | settings (`pydantic-settings`), database engine/session and RLS context, security (JWT, bcrypt, RBAC), middleware |
| `backend/app/models/entities.py` | 36 SQLAlchemy models (see [DATABASE_SCHEMA](DATABASE_SCHEMA.md)) |
| `backend/app/api/v1` | 12 routers, 85 paths / 100 operations ([API_DOCUMENTATION](API_DOCUMENTATION.md)) |
| `backend/app/services` | business logic: ingestion & versioning, assessments, register sync, risk, monitoring/escalation, audit assistant, reports (PDF/CSV/XLSX), simulation, dashboard, index lifecycle |
| `backend/app/integrations/n8n.py` | outbound event webhook (fire-and-forget, delivery log) |
| `ai_engine/*` | AI/ML library — no web or DB dependency (see [AI_ML_ARCHITECTURE](AI_ML_ARCHITECTURE.md)) |
| `frontend/src` | App Router pages under `app/(app)/*`, shared UI kit, SWR data hooks |

## Operating modes

| Mode | Behaviour |
|---|---|
| **Research** | Library, Copilot, version comparison over ingested official texts. |
| **Real-time** | Scheduler syncs automated sources (default every 6 h) and runs deadline scans (hourly). Every screen shows the real last-sync timestamp; failures are shown on the ingestion page and in system status. No data is fabricated to look live. |
| **Simulation** | User-written hypothetical regulatory text is analysed against the obligation library and internal controls. Results are stored in `simulations`, labelled *Hypothetical simulation*, and never alter the library, register or findings. |

## User flow

```mermaid
flowchart TD
  L[Login] --> CC[Command Center]
  CC --> RI[Regulatory Intelligence:<br/>new update arrives]
  RI -->|Create impact review task| T[Remediation task]
  RI -->|Open regulation| V[Versions & diff]
  V --> CP[Ask Copilot with citations]
  CC --> DOC[Upload policy]
  DOC --> AS[Run assessment]
  AS --> F[Findings pending review]
  F -->|Approve / modify / reject| REG[Obligation register updated]
  F -->|Raise| RISK[Risk register]
  F -->|Raise| T
  T -->|Submit with evidence| VER[Verifier ≠ assignee closes]
  REG --> MON[Deadline scan · escalations · n8n alerts]
  RISK --> AUD[Audit checklist & evidence]
  AUD --> REP[Reports PDF/CSV/XLSX]
```

## n8n automation

```mermaid
sequenceDiagram
  participant N as n8n
  participant A as FinReg API
  participant S as Official sources
  participant C as Slack / e-mail
  N->>A: POST /integrations/n8n/sync-due (X-Service-Token) every 6 h
  A->>S: Federal Register / eCFR / RSS requests (rate-limited)
  A-->>N: per-source status (failures included)
  A->>N: webhook regulatory_update.detected (critical/high)
  N->>C: alert with authority, title, official link
  N->>A: POST /integrations/n8n/deadline-scan hourly
  A-->>N: counts (upcoming, overdue, escalated)
  N->>A: GET /integrations/n8n/digest weekly
  N->>C: digest (counts only, no document contents)
```

Integration endpoints can trigger syncs and scans and read counts. They cannot resolve findings, close tasks or
change compliance status — those always need an authenticated human with the right role.

## Scheduling

`backend/app/services/monitoring.py` runs a daemon thread when `SCHEDULER_ENABLED=true` (disabled in tests):
due feed syncs every `FEED_SYNC_INTERVAL_MINUTES` per source and deadline scans every
`DEADLINE_SCAN_INTERVAL_MINUTES`. In a multi-replica deployment, run one scheduler replica (or disable it and let
n8n drive the same endpoints).
