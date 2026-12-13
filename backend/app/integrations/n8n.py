"""Outbound events to n8n (optional).

When ``N8N_WEBHOOK_URL`` is configured, platform events (new critical regulatory update,
overdue obligation escalation, notification created, assessment completed) are POSTed to
n8n, whose workflows (automation/n8n/*.json) route them to email/Slack/ticketing. Delivery
is fire-and-forget on a background thread; failures are logged, never raised into the
request path, and recorded in the in-memory delivery log exposed on the admin status page.
"""
from __future__ import annotations

import logging
import threading
from collections import deque
from datetime import datetime, timezone

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)
_deliveries: deque = deque(maxlen=100)


def emit_event(event: str, payload: dict) -> None:
    url = get_settings().n8n_webhook_url
    if not url:
        return
    body = {"event": event, "emitted_at": datetime.now(timezone.utc).isoformat(), "payload": payload}

    def _send():
        rec = {"event": event, "at": body["emitted_at"]}
        try:
            r = httpx.post(url, json=body, timeout=10)
            rec["status"] = r.status_code
        except httpx.HTTPError as exc:
            rec["status"] = "error"
            rec["error"] = str(exc)[:200]
            log.warning("n8n delivery failed for %s: %s", event, exc)
        _deliveries.append(rec)

    threading.Thread(target=_send, daemon=True).start()


def delivery_log() -> list[dict]:
    return list(_deliveries)
