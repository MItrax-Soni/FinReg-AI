"""Integration fixtures: an isolated SQLite database seeded with a small slice of the verified
corpus and two organisations, served through FastAPI's TestClient."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="finreg_test_"))
os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
    "UPLOAD_DIR": str(_TMP / "uploads"),
    "REPORT_DIR": str(_TMP / "reports"),
    "BUILD_INDEX_ON_STARTUP": "false",
    "SCHEDULER_ENABLED": "false",
    "SERVICE_TOKEN": "test-service-token-0123456789abcdef",
    "JWT_SECRET": "test-secret-" + "x" * 40,
    "LLM_PROVIDER": "extractive",
    "N8N_WEBHOOK_URL": "",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ["us-31cfr1020.220", "us-31cfr1010.230", "us-12cfr53.3", "us-12cfr225.302", "us-31cfr1010.311", "in-rbi-13163"]
PASSWORD = "Integration-Test-Pass-1"


@pytest.fixture(scope="session")
def app():
    from app.core.database import SessionLocal
    from app.core.security import hash_password
    from app.main import app as fastapi_app
    from app.models import Organization, Role, User
    from app.services import regulatory
    from app.services.bootstrap import bootstrap
    from app.services.index import build_index

    with SessionLocal() as db:
        bootstrap(db)
        for key in CORPUS:
            regulatory.load_snapshot(db, json.loads((ROOT / "data/corpus/snapshots" / f"{key}.json").read_text(encoding="utf-8")))
        roles = {r.name: r for r in db.query(Role)}
        for slug in ("alpha", "beta"):
            org = Organization(name=f"Org {slug}", slug=slug, jurisdictions=["US"], business_units=["Ops"], data_origin="synthetic_demo")
            db.add(org)
            db.flush()
            for role in ("admin", "cco", "compliance_analyst", "viewer", "internal_auditor"):
                db.add(User(organization_id=org.id, email=f"{role}@{slug}.example.com", full_name=f"{role} {slug}",
                            hashed_password=hash_password(PASSWORD), role_id=roles[role].id))
            db.add(User(organization_id=org.id, email=f"lockout@{slug}.example.com", full_name="Lockout target",
                        hashed_password=hash_password(PASSWORD), role_id=roles["viewer"].id))
        db.commit()
    build_index()
    yield fastapi_app
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app) as c:
        yield c


def login(client: TestClient, email: str, password: str = PASSWORD) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password}, headers={"X-Token-Response": "1", "X-Requested-With": "FinRegAI"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def tokens(client):
    return {f"{role}@{slug}": login(client, f"{role}@{slug}.example.com")
            for slug in ("alpha", "beta") for role in ("admin", "cco", "compliance_analyst", "viewer", "internal_auditor")}
