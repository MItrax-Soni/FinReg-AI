"""Audit logging (system_activity_logs) and notification helpers."""
from __future__ import annotations

import logging
import re

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import Notification, SystemActivityLog, User

log = logging.getLogger("finreg.activity")

_SENSITIVE_KEYS = re.compile(r"pass(word)?|secret|token|api[_-]?key|authorization|cookie", re.I)


def redact(obj):
    """Remove secrets from structures before they are persisted or logged."""
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if _SENSITIVE_KEYS.search(str(k)) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str) and len(obj) > 2000:
        return obj[:2000] + "…"
    return obj


def record(db: Session, action: str, *, org_id: int | None, user_id: int | None = None, entity_type: str | None = None,
           entity_id=None, details: dict | None = None, request: Request | None = None, outcome: str = "success",
           commit: bool = True) -> None:
    entry = SystemActivityLog(
        organization_id=org_id, user_id=user_id, action=action, entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None, details=redact(details or {}),
        ip_address=(request.client.host if request and request.client else None),
        request_id=getattr(request.state, "request_id", None) if request else None, outcome=outcome,
    )
    db.add(entry)
    if commit:
        db.commit()
    log.info("%s org=%s user=%s %s:%s %s", action, org_id, user_id, entity_type, entity_id, outcome)


def notify(db: Session, *, org_id: int, title: str, body: str = "", type_: str = "info", severity: str = "info",
           user_id: int | None = None, link: str | None = None, dedupe_key: str | None = None,
           roles: list[str] | None = None, commit: bool = True) -> int:
    """Create notifications for a user, for all users with given roles, or org-wide (user_id None)."""
    targets: list[int | None]
    if roles:
        users = db.query(User).filter(User.organization_id == org_id, User.is_active.is_(True)).all()
        targets = [u.id for u in users if u.role.name in roles] or [None]
    else:
        targets = [user_id]
    created = 0
    for uid in targets:
        if dedupe_key:
            exists = db.query(Notification.id).filter(Notification.organization_id == org_id,
                                                      Notification.dedupe_key == dedupe_key,
                                                      Notification.user_id == uid).first()
            if exists:
                continue
        db.add(Notification(organization_id=org_id, user_id=uid, type=type_, severity=severity, title=title[:300],
                            body=body, link=link, dedupe_key=dedupe_key, delivered_channels=["in_app"]))
        created += 1
    if commit:
        db.commit()
    if created:
        from app.integrations.n8n import emit_event

        emit_event("notification.created", {"organization_id": org_id, "title": title, "severity": severity,
                                            "type": type_, "link": link, "recipients": created})
    return created
