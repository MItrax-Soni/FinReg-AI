"""Idempotent bootstrap: schema (dev/SQLite), roles, permissions and reference data."""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import Base, engine
from app.core.security import PERMISSIONS, ROLE_DEFINITIONS
from app.models import Permission, Role
from app.services import regulatory

log = logging.getLogger(__name__)


def create_schema() -> None:
    """SQLite/dev convenience. PostgreSQL deployments use Alembic migrations (database/migrations)."""
    Base.metadata.create_all(engine)


def ensure_roles(db: Session) -> None:
    perms = {p.code: p for p in db.scalars(select(Permission))}
    for code, desc in PERMISSIONS.items():
        if code not in perms:
            perms[code] = Permission(code=code, description=desc)
            db.add(perms[code])
    db.flush()
    for name, d in ROLE_DEFINITIONS.items():
        role = db.scalar(select(Role).where(Role.name == name))
        if not role:
            role = Role(name=name, display_name=d["display"], description=d["desc"])
            db.add(role)
        role.display_name, role.description = d["display"], d["desc"]
        role.permissions = [perms[c] for c in sorted(d["perms"])]
    db.commit()


def bootstrap(db: Session) -> None:
    if get_settings().is_sqlite:
        create_schema()
    ensure_roles(db)
    regulatory.ensure_reference_data(db)
