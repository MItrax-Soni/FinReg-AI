"""Authentication, sessions and role-based access control."""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db, set_org_context
from app.models import RevokedToken, User

settings = get_settings()

PERMISSIONS: dict[str, str] = {
    "regulations:read": "View regulations, updates and versions",
    "regulations:ingest": "Trigger source syncs and upload regulatory documents",
    "copilot:use": "Use the AI Regulation Copilot",
    "policies:read": "View internal policy documents",
    "policies:upload": "Upload and delete internal policy documents",
    "assessments:read": "View compliance assessments and findings",
    "assessments:run": "Run compliance gap assessments",
    "findings:review": "Approve, reject or modify compliance findings",
    "obligations:read": "View the obligation register",
    "obligations:manage": "Assign, update and import obligations",
    "risks:read": "View the risk register",
    "risks:manage": "Create and update risk assessments",
    "risk_config:manage": "Change risk scoring configuration",
    "audits:read": "View audits",
    "audits:manage": "Plan audits, manage checklists and audit findings",
    "evidence:read": "View/download evidence",
    "evidence:upload": "Upload evidence",
    "remediation:read": "View remediation tasks",
    "remediation:manage": "Create, assign and update remediation tasks",
    "reports:generate": "Generate and download reports",
    "simulation:run": "Run hypothetical regulatory change simulations",
    "users:manage": "Manage users and roles",
    "logs:read": "View system activity logs",
    "system:read": "View model evaluations and system status",
}

_READ = {p for p in PERMISSIONS if p.endswith(":read")}
ROLE_DEFINITIONS: dict[str, dict] = {
    "admin": {"display": "Institution Administrator", "desc": "FinTech founder / institution administrator — full access.",
              "perms": set(PERMISSIONS)},
    "cco": {"display": "Chief Compliance Officer", "desc": "Oversees compliance status, critical changes and findings.",
            "perms": set(PERMISSIONS) - {"users:manage"}},
    "compliance_analyst": {"display": "Compliance Analyst", "desc": "Researches regulations, maps controls, runs gap assessments.",
                           "perms": _READ - {"logs:read"} | {"regulations:ingest", "copilot:use", "policies:upload", "assessments:run",
                                                            "findings:review", "obligations:manage", "evidence:upload",
                                                            "remediation:manage", "reports:generate", "simulation:run"}},
    "risk_manager": {"display": "Risk Manager", "desc": "Assesses risks, tracks remediation and control weaknesses.",
                     "perms": _READ - {"logs:read"} | {"copilot:use", "risks:manage", "risk_config:manage", "remediation:manage",
                                                      "reports:generate", "simulation:run", "evidence:upload"}},
    "internal_auditor": {"display": "Internal Auditor", "desc": "Independent review of evidence, history and audit findings.",
                         "perms": _READ | {"copilot:use", "audits:manage", "evidence:upload", "reports:generate"}},
    "viewer": {"display": "Read-only Viewer", "desc": "Read-only access to regulatory and compliance data.",
               "perms": _READ - {"logs:read", "system:read"}},
}


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def validate_password_strength(pw: str) -> list[str]:
    errors = []
    if len(pw) < 12:
        errors.append("at least 12 characters")
    if not any(c.isupper() for c in pw) or not any(c.islower() for c in pw):
        errors.append("upper- and lower-case letters")
    if not any(c.isdigit() for c in pw):
        errors.append("a digit")
    return errors


def create_access_token(user: User) -> tuple[str, datetime]:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    payload = {"sub": str(user.id), "org": user.organization_id, "role": user.role.name,
               "jti": secrets.token_hex(16), "exp": exp, "iat": datetime.now(timezone.utc)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm), exp


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


@dataclass
class CurrentUser:
    user: User
    permissions: set[str]
    token_claims: dict

    @property
    def id(self) -> int:
        return self.user.id

    @property
    def org_id(self) -> int:
        return self.user.organization_id

    def can(self, perm: str) -> bool:
        return perm in self.permissions


def _extract_token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(settings.cookie_name)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    token = _extract_token(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        claims = decode_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session")
    if db.get(RevokedToken, claims.get("jti", "")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session revoked")
    user = db.get(User, int(claims["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User inactive")
    # Token must match the user's current organisation (guards against stale tokens after moves).
    if claims.get("org") != user.organization_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid session")
    set_org_context(db, user.organization_id)
    request.state.user_id = user.id
    request.state.org_id = user.organization_id
    return CurrentUser(user, {p.code for p in user.role.permissions}, claims)


def require(*perms: str):
    """Dependency factory: the current user must hold every listed permission."""

    def dep(cu: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        missing = [p for p in perms if p not in cu.permissions]
        if missing:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {', '.join(missing)}")
        return cu

    return dep


def require_service_token(request: Request) -> None:
    """For automation (n8n) endpoints: shared secret in X-Service-Token."""
    expected = settings.service_token
    got = request.headers.get("x-service-token", "")
    if not expected or not secrets.compare_digest(expected, got):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid service token")


def revoke(db: Session, claims: dict) -> None:
    db.merge(RevokedToken(jti=claims["jti"], expires_at=datetime.fromtimestamp(claims["exp"], tz=timezone.utc)))
    db.commit()


def purge_revoked(db: Session) -> int:
    rows = db.scalars(select(RevokedToken).where(RevokedToken.expires_at < datetime.now(timezone.utc))).all()
    for r in rows:
        db.delete(r)
    db.commit()
    return len(rows)
