# API Documentation

Base URL: `/api/v1` (the web app proxies `/api/*` to the API). Interactive OpenAPI docs: **`/api/docs`**
(Swagger UI) and `/api/openapi.json`. 85 paths / 100 operations. Health check: `GET /api/health`.

## Conventions

* **Auth:** session cookie `finreg_session` (set by `POST /auth/login`) or `Authorization: Bearer <jwt>`.
  To receive the token in the login response body, send `X-Token-Response: 1`.
* **CSRF:** cookie-authenticated `POST/PUT/PATCH/DELETE` requests must include `X-Requested-With: FinRegAI`.
* **Permissions:** each endpoint requires a permission code (see [SECURITY_AND_GOVERNANCE](SECURITY_AND_GOVERNANCE.md));
  missing permission → `403`. Resources of another organisation → `404`.
* **Pagination:** list endpoints that page return `{items, total, page, page_size, pages}` (`page_size` ≤ 200).
* **Errors:** `{"detail": "..."}`; `422` validation errors list fields without echoing values; `500` responses
  contain only a `request_id`. Rate limiting → `429` with `Retry-After`.
* **n8n integration** endpoints (`/integrations/n8n/*`) authenticate with `X-Service-Token: $SERVICE_TOKEN` instead
  of a user session.

## Example: log in and ask the Copilot

```bash
curl -s -c jar -H "Content-Type: application/json" -H "X-Requested-With: FinRegAI" \
  -d '{"email":"compliance.analyst@meridianbank.example.com","password":"FinReg-Demo-2026!"}' \
  http://localhost:8000/api/v1/auth/login

curl -s -b jar -H "Content-Type: application/json" -H "X-Requested-With: FinRegAI" \
  -d '{"question":"What does RBI require for periodic updation of KYC?","jurisdictions":["IN"]}' \
  http://localhost:8000/api/v1/copilot/ask
```

Response (abridged):

```json
{
  "interaction_id": 41, "conversation_id": 12,
  "answer": "...",
  "key_points": [{"statement": "...", "source_ids": ["S1"], "quote_verified": true, "support_status": "supported"}],
  "citations": [{"source_id": "S1", "authority": "RBI", "citation": "...", "clause": "...", "url": "https://www.rbi.org.in/...",
                 "version": "...", "verification_status": "verified_official_source"}],
  "insufficient_evidence": false,
  "confidence": {"level": "High", "score": 0.82, "reasons": ["..."]},
  "validation": {"groundedness": 1.0, "citation_validity": 1.0},
  "provider": "extractive", "mode": "extractive", "disclaimer": "..."
}
```

## Example: run an assessment and review a finding

```http
POST /api/v1/assessments
{"name": "KYC policy vs RBI KYC Directions", "regulation_ids": [3], "policy_document_ids": [1], "llm_review": false}
→ 200 {"id": 8, "status": "queued", ...}          # poll GET /assessments/8 until status = completed
GET  /api/v1/assessments/8/findings?status=Partially%20Compliant
POST /api/v1/findings/57/review   {"decision": "modified", "status": "Non-Compliant", "notes": "Annex not approved"}
POST /api/v1/findings/57/remediation {"assignee_id": 4, "due_in_days": 30}
POST /api/v1/findings/57/risk        {"owner_id": 5}
```

## Endpoints

### admin

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/admin/users` | Users |
| POST | `/api/v1/admin/users` | Create User |
| GET | `/api/v1/admin/roles` | Roles |
| PATCH | `/api/v1/admin/users/{uid}` | Update User |
| GET | `/api/v1/admin/activity-logs` | Logs |
| GET | `/api/v1/admin/model-evaluations` | Model Evaluations |
| GET | `/api/v1/admin/system-status` | System Status |
| POST | `/api/v1/admin/reindex` | Reindex |
| PATCH | `/api/v1/admin/organization` | Update Org |

### assessments

| Method | Path | Summary |
|---|---|---|
| POST | `/api/v1/assessments` | Create |
| GET | `/api/v1/assessments` | List Assessments |
| GET | `/api/v1/assessments/{aid}` | Get Assessment |
| GET | `/api/v1/assessments/{aid}/findings` | Findings |
| GET | `/api/v1/findings` | All Findings |
| GET | `/api/v1/findings/{fid}` | Finding Detail |
| POST | `/api/v1/findings/{fid}/review` | Review |
| POST | `/api/v1/findings/{fid}/risk` | Risk From Finding |
| POST | `/api/v1/findings/{fid}/remediation` | Task From Finding |

### audits

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/audits` | List Audits |
| POST | `/api/v1/audits` | Create Audit |
| GET | `/api/v1/audits/{aid}` | Audit Detail |
| PATCH | `/api/v1/audits/{aid}` | Update Audit |
| POST | `/api/v1/audits/{aid}/checklist/generate` | Regenerate Checklist |
| PATCH | `/api/v1/checklist-items/{item_id}` | Update Item |
| POST | `/api/v1/audits/{aid}/findings` | Add Finding |
| PATCH | `/api/v1/audit-findings/{fid}` | Update Finding |
| GET | `/api/v1/audit-assistant/insights` | Insights |
| POST | `/api/v1/audit-assistant/summary` | Summary |
| GET | `/api/v1/evidence` | List Evidence |
| POST | `/api/v1/evidence` | Upload Evidence |
| GET | `/api/v1/evidence/{eid}/download` | Download Evidence |
| POST | `/api/v1/evidence/{eid}/verify` | Verify Evidence |

### auth

| Method | Path | Summary |
|---|---|---|
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/logout` | Logout |
| GET | `/api/v1/auth/me` | Me |
| GET | `/api/v1/auth/demo-accounts` | Demo Accounts |

### copilot

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/copilot/status` | Status |
| POST | `/api/v1/copilot/ask` | Ask |
| GET | `/api/v1/copilot/conversations` | Conversations |
| GET | `/api/v1/copilot/conversations/{conv_id}` | Conversation |
| DELETE | `/api/v1/copilot/conversations/{conv_id}` | Delete Conversation |
| POST | `/api/v1/copilot/interactions/{interaction_id}/feedback` | Feedback |

### dashboard

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/dashboard/summary` | Dashboard Summary |

### health

| Method | Path | Summary |
|---|---|---|
| GET | `/api/health` | Health |

### ingestion

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/ingestion/sources` | Sources |
| POST | `/api/v1/ingestion/sources/{code}/sync` | Sync |
| GET | `/api/v1/ingestion/jobs` | Jobs |
| POST | `/api/v1/ingestion/jobs/{job_id}/retry` | Retry |
| POST | `/api/v1/ingestion/upload` | Upload Regulation |
| POST | `/api/v1/ingestion/regulations/{reg_id}/verify` | Verify |

### integrations

| Method | Path | Summary |
|---|---|---|
| POST | `/api/v1/integrations/n8n/sync/{code}` | Sync |
| POST | `/api/v1/integrations/n8n/sync-due` | Sync Due |
| POST | `/api/v1/integrations/n8n/deadline-scan` | Deadline Scan |
| GET | `/api/v1/integrations/n8n/critical-updates` | Critical Updates |
| GET | `/api/v1/integrations/n8n/digest` | Digest |

### notifications

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/notifications` | Notifications |
| POST | `/api/v1/notifications/{nid}/read` | Mark Read |
| POST | `/api/v1/notifications/read-all` | Mark All Read |

### obligations

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/register` | Register |
| POST | `/api/v1/register` | Add To Register |
| GET | `/api/v1/register/summary` | Register Summary |
| PATCH | `/api/v1/register/{entry_id}` | Update Entry |
| POST | `/api/v1/monitoring/scan` | Run Scan |
| GET | `/api/v1/tasks` | Tasks |
| POST | `/api/v1/tasks` | Create Task |
| PATCH | `/api/v1/tasks/{task_id}` | Update Task |

### policies

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/policies/types` | Types |
| GET | `/api/v1/policies` | List Policies |
| POST | `/api/v1/policies` | Upload |
| GET | `/api/v1/policies/{doc_id}` | Detail |
| DELETE | `/api/v1/policies/{doc_id}` | Delete |
| GET | `/api/v1/policies/{doc_id}/download` | Download |

### regulatory-intelligence

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/authorities` | Authorities |
| GET | `/api/v1/taxonomy/topics` | Taxonomy Topics |
| GET | `/api/v1/regulations` | List Regulations |
| GET | `/api/v1/regulations/{reg_id}` | Get Regulation |
| GET | `/api/v1/regulations/{reg_id}/versions/{version_id}/clauses` | Clauses |
| GET | `/api/v1/regulations/{reg_id}/compare` | Compare |
| GET | `/api/v1/regulations/{reg_id}/obligations` | Reg Obligations |
| GET | `/api/v1/obligation-library` | Obligation Library |
| GET | `/api/v1/updates` | List Updates |
| GET | `/api/v1/updates/stats` | Update Stats |
| GET | `/api/v1/updates/{update_id}` | Get Update |
| POST | `/api/v1/updates/{update_id}/review-task` | Create Review Task |

### reports

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/reports/types` | Report Types |
| POST | `/api/v1/reports` | Generate Report |
| GET | `/api/v1/reports` | Report History |
| GET | `/api/v1/reports/{rid}/download` | Download Report |

### risks

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/risks` | List Risks |
| POST | `/api/v1/risks` | Create |
| GET | `/api/v1/risks/heatmap` | Heatmap |
| GET | `/api/v1/risks/config` | Get Config |
| PUT | `/api/v1/risks/config` | Put Config |
| GET | `/api/v1/risks/prioritization-model` | Prioritization Model |
| GET | `/api/v1/risks/{rid}` | Get Risk |
| PATCH | `/api/v1/risks/{rid}` | Update |

### search

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/search` | Search |

### simulation

| Method | Path | Summary |
|---|---|---|
| GET | `/api/v1/simulations` | List Simulations |
| POST | `/api/v1/simulations` | Run Simulation |
| GET | `/api/v1/simulations/{sid}` | Get Simulation |
