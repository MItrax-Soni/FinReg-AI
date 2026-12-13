"""Database engine/session management.

Organisation isolation is enforced in two layers:
1. Application layer — every org-scoped query goes through ``OrgScope`` helpers that add
   ``organization_id = :current_org`` (see repositories/scoped.py).
2. Database layer (PostgreSQL only) — row-level security policies (migration 0002) compare
   each row's organization_id with the ``app.current_org_id`` session setting, which
   :func:`set_org_context` sets per request/transaction.
"""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import JSON, create_engine, event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    if url.startswith("sqlite"):
        eng = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(eng, "connect")
        def _pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

        return eng
    eng = create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)

    @event.listens_for(eng, "checkin")
    def _clear_tenant(dbapi_conn, _record):
        # The tenant setting is session-scoped; never let it leak to the next pool user.
        try:
            cur = dbapi_conn.cursor()
            cur.execute("SELECT set_config('app.current_org_id', '', false)")
            cur.close()
            dbapi_conn.commit()
        except Exception:  # broken connection: the pool will discard it
            pass

    return eng


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def set_org_context(db: Session, org_id: int | None) -> None:
    """Bind the current organisation to the DB session for PostgreSQL RLS policies."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT set_config('app.current_org_id', :v, false)"), {"v": str(org_id) if org_id else ""})
