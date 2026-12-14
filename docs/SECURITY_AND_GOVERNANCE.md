# Security and Governance

## Authentication

* Passwords hashed with **bcrypt**; strength rule for new users (≥ 12 characters, upper- and lower-case letters, a digit).
* Login returns a signed **JWT** (HS256, `JWT_SECRET`, default 8 h) in an `httpOnly`, `SameSite=Lax` cookie
  (`Secure` when `COOKIE_SECURE=true`). API clients may use a Bearer token, which is only returned when they
  explicitly request it with `X-Token-Response: 1`.
* **Lockout** after 5 failed attempts for 15 minutes; failures return one generic message (no user enumeration).
* **Logout** revokes the token id (`revoked_tokens`); deactivated users are rejected on every request.
* In `production` the app refuses to start without a strong `JWT_SECRET`.

## Request protection

| Control | Implementation |
|---|---|
| CSRF | Mutating `/api/` requests authenticated by cookie must send `X-Requested-With: FinRegAI` (a custom header cross-site forms cannot set); login is covered too |
| Rate limiting | Per client per minute (`RATE_LIMIT_PER_MINUTE`, default 240) and a stricter limit on Copilot / audit-assistant routes (20) |
| CORS | Explicit allow-list (`CORS_ORIGINS`), credentials only for listed origins |
| Security headers | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy` (Next.js) |
| Validation | Pydantic models with length/pattern limits on every body; validation errors never echo submitted values |
| Errors | Unhandled errors return a generic message with a request id; details only in server logs |
| Uploads | Extension allow-list, content magic-byte check, size limit (`MAX_UPLOAD_MB`), SHA-256 checksum, random server-side storage names, path-traversal guard on download |

## Authorisation (RBAC)

24 permission codes, 6 roles:

| Role | Summary |
|---|---|
| Administrator | everything, including user management and verifying manual uploads |
| Chief Compliance Officer | everything except user management; reviews findings |
| Compliance Analyst | regulations, Copilot, policies, assessments, register, remediation, reports — **cannot approve findings** |
| Risk Manager | risk register and configuration, remediation, reports |
| Internal Auditor | audits, checklists, evidence, audit findings, reports, read access elsewhere |
| Viewer | read-only |

Every endpoint declares its permission; the UI hides controls the user lacks, but the server is authoritative.

### Segregation of duties (four-eyes)

* A finding's status only reaches the register after a reviewer with `findings:review` approves or modifies it;
  rejection requires notes.
* Remediation tasks: completion requires the task to be in `pending_verification` with evidence or notes, **and**
  the verifier must be someone other than the assignee.
* Evidence is marked verified only by someone other than the uploader.
* Audit checklist items can be marked satisfactory only with linked evidence or testing notes.
* Accepting a risk requires a rationale; risk-configuration changes are logged and re-scoring keeps history.
* Nothing is auto-resolved: scheduler and n8n can notify and escalate, never close or approve.

## Multi-tenant isolation

1. **Application layer:** all tenant queries go through `scoped(Model, org_id)` / `get_owned()`; ids belonging to
   another organisation return **404** (no existence leak). Integration tests cover cross-organisation access.
2. **Database layer (PostgreSQL):** RLS `ENABLE` + `FORCE` with a `tenant_isolation` policy on 20 tenant tables,
   keyed on `app.current_org_id`, reset on connection check-in. The API connects as `finreg_app`
   (`NOSUPERUSER NOBYPASSRLS`). Verified: with org A's context, org B rows are invisible, cross-org inserts fail
   the policy and cross-org updates affect 0 rows (`backend/tests/integration/test_rls_postgres.py`).

## AI safety and governance

* **Untrusted content:** uploaded and retrieved text is screened for six prompt-injection pattern families,
  neutralised, escaped and wrapped as data; the model has no tools and cannot modify records. Flags are surfaced to
  users and logged. Advisory LLM opinions cannot change statuses.
* **No fabrication:** citations come only from retrieved chunks and are validated; insufficient evidence is stated
  explicitly; LLM failures fall back to extractive mode and are disclosed in the answer.
* **Provenance labels** on every record (official / admin-verified / unverified upload / synthetic demo /
  hypothetical simulation) in the UI, exports and reports.
* **Disclaimers:** every AI answer, finding view and report states that output is decision support — not legal
  advice, regulator approval or compliance certification.
* **Traceability:** `ai_interactions` stores query, response, provider/model/mode, retrieved chunk ids, groundedness,
  confidence, injection flags, latency and token usage; users can flag incorrect citations.
* **Model governance:** each training/evaluation run is recorded in `model_evaluations` with data provenance; a
  deployment gate prevents shipping a model that underperforms its baseline (the supervised topic classifier was
  rejected this way). Experimental models trained on synthetic data are labelled and not used for live decisions.
* **No single paid dependency:** every feature works in extractive mode without any LLM key.

## Secrets and logging

* Secrets only in environment variables (`.env`, never committed; `.env.example` has placeholders). No key is
  present in frontend code; the browser talks to the backend through a same-origin proxy.
* LLM credentials are read only by the backend (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or an `ant auth login`
  profile).
* The activity log records action, actor, entity, outcome, IP and request id — never passwords, tokens, document
  contents or prompt text. Failed logins are logged without the attempted password.

## Data handling

* Regulatory text: public official sources with attribution and links; robots.txt and rate limits respected.
* Uploaded policies and evidence stay in the deployment's storage; nothing is sent to an LLM unless a generative
  provider is configured, and then only the excerpts needed for the specific question or advisory review.
* Demo organisations and all their records are synthetic.

## Known limitations

* The in-memory rate limiter and revoked-token checks are per process; use a shared store (e.g. Redis) for
  multiple API replicas.
* SQLite mode has application-layer isolation only (no RLS).
* No SSO/MFA integration yet (see [DEVELOPMENT_ROADMAP](DEVELOPMENT_ROADMAP.md)).
