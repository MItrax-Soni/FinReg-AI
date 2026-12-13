"""PostgreSQL row-level-security tests. Run against a migrated, seeded database:

    TEST_PG_APP_URL=postgresql+psycopg://finreg_app:<pw>@localhost:5432/finreg pytest -k rls

Skipped when TEST_PG_APP_URL is not set. Must use the least-privilege application role
(superusers bypass RLS by design in PostgreSQL)."""
from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text

URL = os.environ.get("TEST_PG_APP_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_PG_APP_URL not set")


@pytest.fixture(scope="module")
def conn():
    eng = create_engine(URL)
    with eng.connect() as c:
        yield c
    eng.dispose()


def _ctx(conn, org):
    conn.execute(text("SELECT set_config('app.current_org_id', :v, false)"), {"v": str(org)})


def test_role_is_not_superuser(conn):
    row = conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
    assert row == (False, False)


def test_tenant_rows_hidden(conn):
    orgs = [r[0] for r in conn.execute(text("SELECT DISTINCT organization_id FROM policy_documents ORDER BY 1"))]
    if len(orgs) < 2:
        pytest.skip("needs two organisations with documents")
    a, b = orgs[:2]
    _ctx(conn, a)
    assert conn.execute(text("SELECT count(*) FROM policy_documents WHERE organization_id = :b"), {"b": b}).scalar() == 0
    assert conn.execute(text("SELECT count(*) FROM compliance_findings WHERE organization_id = :b"), {"b": b}).scalar() == 0
    assert conn.execute(text("UPDATE policy_documents SET filename = filename WHERE organization_id = :b"), {"b": b}).rowcount == 0
    conn.rollback()


def test_cross_tenant_insert_blocked(conn):
    orgs = [r[0] for r in conn.execute(text("SELECT id FROM organizations ORDER BY 1"))]
    _ctx(conn, orgs[0])
    with pytest.raises(Exception):
        conn.execute(text("INSERT INTO notifications (organization_id, type, severity, title, body, delivered_channels, created_at) "
                          "VALUES (:o, 'x', 'info', 't', '', '[]', now())"), {"o": orgs[-1]})
    conn.rollback()
