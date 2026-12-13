from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, create_access_token, get_current_user, revoke, verify_password
from app.models import Organization, User
from app.schemas import serializers as S
from app.services import activity

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    now = datetime.now(timezone.utc)
    generic = HTTPException(401, "Invalid email or password")
    if not user:
        activity.record(db, "auth.login", org_id=None, details={"email": body.email}, request=request, outcome="failure")
        raise generic
    locked = user.locked_until and (user.locked_until if user.locked_until.tzinfo else user.locked_until.replace(tzinfo=timezone.utc)) > now
    if locked:
        activity.record(db, "auth.login", org_id=user.organization_id, user_id=user.id, details={"reason": "locked"},
                        request=request, outcome="failure")
        raise HTTPException(423, "Account temporarily locked after repeated failed attempts")
    if not user.is_active or not verify_password(body.password, user.hashed_password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_count = 0
        db.commit()
        activity.record(db, "auth.login", org_id=user.organization_id, user_id=user.id, details={"reason": "bad_credentials"},
                        request=request, outcome="failure")
        raise generic
    user.failed_login_count, user.locked_until, user.last_login_at = 0, None, now
    db.commit()
    token, exp = create_access_token(user)
    response.set_cookie(settings.cookie_name, token, httponly=True, secure=settings.cookie_secure, samesite="lax",
                        max_age=settings.access_token_minutes * 60, path="/")
    activity.record(db, "auth.login", org_id=user.organization_id, user_id=user.id, request=request)
    return {"user": S.user(user, include_perms=True), "organization": S.org(user.organization), "expires_at": exp.isoformat(),
            "access_token": token if request.headers.get("x-token-response") == "1" else None}


@router.post("/logout")
def logout(request: Request, response: Response, cu: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    revoke(db, cu.token_claims)
    response.delete_cookie(settings.cookie_name, path="/")
    activity.record(db, "auth.logout", org_id=cu.org_id, user_id=cu.id, request=request)
    return {"ok": True}


@router.get("/me")
def me(cu: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"user": S.user(cu.user, include_perms=True), "organization": S.org(cu.user.organization),
            "session_expires_at": datetime.fromtimestamp(cu.token_claims["exp"], tz=timezone.utc).isoformat()}


@router.get("/demo-accounts")
def demo_accounts(db: Session = Depends(get_db)):
    """Lists synthetic demo accounts (only users of organisations flagged synthetic_demo)."""
    if settings.environment == "production":
        return {"accounts": []}
    rows = db.execute(select(User, Organization).join(Organization).where(Organization.data_origin == "synthetic_demo")
                      .order_by(Organization.id, User.id)).all()
    return {"accounts": [{"email": u.email, "full_name": u.full_name, "role": u.role.display_name, "organization": o.name}
                         for u, o in rows],
            "password_hint": "See README — demo password is set by DEMO_PASSWORD at seed time."}
