# n8n workflows

Import these into n8n (Workflows → Import from file). They contain no credentials; the delivery nodes are
`No-Op` placeholders to replace with your Slack / e-mail / ticketing node.

| File | Trigger | Calls |
|---|---|---|
| `01_regulatory_feed_sync.json` | every 6 h | `POST /integrations/n8n/sync-due` |
| `02_deadline_escalation_scan.json` | hourly | `POST /integrations/n8n/deadline-scan` |
| `03_critical_update_alerts.json` | webhook `finreg-events` | receives `regulatory_update.detected`, `obligation.escalated`, `assessment.completed`, `notification.created` |
| `04_weekly_compliance_digest.json` | Mondays 08:00 | `GET /integrations/n8n/digest`, `GET /integrations/n8n/critical-updates` |

Environment for the n8n container: `FINREG_API_URL` (e.g. `http://api:8000/api/v1`) and `FINREG_SERVICE_TOKEN`
(must equal the API's `SERVICE_TOKEN`). The integration endpoints can trigger syncs and scans and read counts;
they cannot resolve findings, close tasks or change compliance status.
