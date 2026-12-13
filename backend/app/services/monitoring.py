"""Obligation/deadline monitoring, escalation and the background scheduler."""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.integrations.n8n import emit_event
from app.models import Organization, OrganizationObligation, RemediationTask, User
from app.services import activity

log = logging.getLogger(__name__)
settings = get_settings()

FREQUENCY_DELTA = {"daily": relativedelta(days=1), "weekly": relativedelta(weeks=1), "monthly": relativedelta(months=1),
                   "quarterly": relativedelta(months=3), "semi-annual": relativedelta(months=6), "annual": relativedelta(years=1),
                   "every 2 years": relativedelta(years=2), "every 8 years": relativedelta(years=8),
                   "every 10 years": relativedelta(years=10), "ongoing": relativedelta(months=3)}
UPCOMING_DAYS = 14
_scheduler_state = {"running": False, "last_tick": None, "last_deadline_scan": None, "last_feed_sync": None, "errors": []}


def next_review(frequency: str | None, from_date: date) -> date | None:
    d = FREQUENCY_DELTA.get((frequency or "").lower())
    return from_date + d if d else None


def scan_deadlines(db: Session, today: date | None = None) -> dict:
    """Notify on upcoming/overdue obligations and remediation tasks; escalate overdue items.

    Escalation levels: 1 = owner notified of overdue item; 2 (>7 days overdue) = CCO notified;
    3 (>30 days) = admin notified. Notifications are deduplicated per item per level.
    """
    today = today or date.today()
    stats = {"upcoming": 0, "overdue": 0, "escalated": 0, "tasks_overdue": 0, "notifications": 0}
    for org in db.scalars(select(Organization)):
        for e in db.scalars(select(OrganizationObligation).where(OrganizationObligation.organization_id == org.id)):
            due = min([d for d in (e.due_date, e.next_review_at) if d], default=None)
            if not due:
                continue
            label = f"{e.obligation.regulation.citation} {e.obligation.clause_ref}"
            if today <= due <= today + timedelta(days=UPCOMING_DAYS):
                stats["upcoming"] += 1
                stats["notifications"] += activity.notify(
                    db, org_id=org.id, user_id=e.owner_id, title=f"Obligation due {due.isoformat()}: {label}",
                    body=e.obligation.description[:300], type_="deadline", severity="medium", link=f"/obligations?id={e.id}",
                    dedupe_key=f"obl-upcoming:{e.id}:{due}", commit=False)
            elif due < today:
                stats["overdue"] += 1
                days = (today - due).days
                level = 3 if days > 30 else (2 if days > 7 else 1)
                if level > e.escalation_level:
                    e.escalation_level = level
                    stats["escalated"] += 1
                    roles = {1: None, 2: ["cco"], 3: ["cco", "admin"]}[level]
                    stats["notifications"] += activity.notify(
                        db, org_id=org.id, user_id=e.owner_id, roles=roles,
                        title=f"Overdue obligation ({days} days, escalation L{level}): {label}",
                        body=e.obligation.description[:300], type_="escalation", severity="high" if level > 1 else "medium",
                        link=f"/obligations?id={e.id}", dedupe_key=f"obl-overdue:{e.id}:L{level}", commit=False)
                    emit_event("obligation.escalated", {"organization_id": org.id, "register_id": e.id, "level": level,
                                                        "days_overdue": days, "obligation": label})
        for t in db.scalars(select(RemediationTask).where(RemediationTask.organization_id == org.id,
                                                          RemediationTask.status.in_(["open", "in_progress"]))):
            if t.due_date and t.due_date < today:
                stats["tasks_overdue"] += 1
                days = (today - t.due_date).days
                level = 2 if days > 7 else 1
                if level > t.escalation_level:
                    t.escalation_level = level
                    stats["notifications"] += activity.notify(
                        db, org_id=org.id, user_id=t.assignee_id, roles=["cco"] if level == 2 else None,
                        title=f"Overdue remediation task ({days} days): {t.title[:150]}", type_="escalation",
                        severity="high" if level == 2 else "medium", link=f"/obligations?tab=remediation&task={t.id}",
                        dedupe_key=f"task-overdue:{t.id}:L{level}", commit=False)
    db.commit()
    _scheduler_state["last_deadline_scan"] = time.time()
    return stats


def _loop():
    from app.services import ingestion

    _scheduler_state["running"] = True
    last_deadline = 0.0
    while True:
        _scheduler_state["last_tick"] = time.time()
        try:
            with SessionLocal() as db:
                if time.time() - last_deadline > settings.deadline_scan_interval_minutes * 60:
                    scan_deadlines(db)
                    last_deadline = time.time()
                for src in ingestion.due_sources(db):
                    ingestion.sync_source(db, src, trigger="scheduler")
                    _scheduler_state["last_feed_sync"] = time.time()
        except Exception as exc:  # never kill the loop
            log.exception("Scheduler tick failed")
            _scheduler_state["errors"] = (_scheduler_state["errors"] + [f"{time.time():.0f}: {exc}"])[-10:]
        time.sleep(60)


def start_scheduler() -> None:
    if _scheduler_state["running"]:
        return
    threading.Thread(target=_loop, daemon=True, name="finreg-scheduler").start()


def scheduler_status() -> dict:
    return {**_scheduler_state, "enabled": settings.scheduler_enabled}


def users_by_role(db: Session, org_id: int, role: str) -> list[User]:
    return [u for u in db.scalars(select(User).where(User.organization_id == org_id)) if u.role.name == role]
