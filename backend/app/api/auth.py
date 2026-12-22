from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditLog, AuthSession, Role, User
from app.settings import get_settings

COOKIE = "presales_session"
MAX_FAILED = 10
LOCK_FOR = timedelta(minutes=5)

router = APIRouter(prefix="/auth", tags=["auth"])
hasher = PasswordHasher()
# Verified when the account does not exist, so both cases take the same time.
_DUMMY_HASH = hasher.hash(secrets.token_hex(16))

Db = Annotated[Session, Depends(get_db)]


def audit(db: Session, user: User | None, action: str, project_id: uuid.UUID | None = None, **detail: object) -> None:
    db.add(AuditLog(user_id=user.id if user else None, project_id=project_id, action=action, detail=detail))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(db: Db, presales_session: Annotated[str | None, Cookie()] = None) -> User:
    session = db.get(AuthSession, _digest(presales_session)) if presales_session else None
    if not session or session.expires_at <= datetime.now(UTC) or not session.user.active:
        raise HTTPException(401, "Bạn cần đăng nhập.")
    return session.user


CurrentUser = Annotated[User, Depends(current_user)]


def require(*roles: Role):
    def guard(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Vai trò của bạn không có quyền làm việc này.")
        return user

    return guard


Editor = Annotated[User, Depends(require(Role.admin, Role.engineer))]
Admin = Annotated[User, Depends(require(Role.admin))]


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str
    role: Role
    active: bool


@router.post("/login", response_model=UserOut)
def login(body: Login, response: Response, db: Db) -> User:
    now = datetime.now(UTC)
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()).with_for_update())
    try:
        hasher.verify(user.password_hash if user else _DUMMY_HASH, body.password)
        ok = user is not None
    except VerificationError:
        ok = False
    if user and user.locked_until and user.locked_until > now:
        raise HTTPException(429, "Đăng nhập sai quá nhiều lần. Hãy thử lại sau 5 phút.")
    if not ok or not user.active:
        if user:
            user.failed_logins += 1
            if user.failed_logins >= MAX_FAILED:
                user.failed_logins, user.locked_until = 0, now + LOCK_FOR
            audit(db, user, "auth.login_failed")
            db.commit()
        raise HTTPException(401, "Email hoặc mật khẩu không đúng.")

    user.failed_logins, user.locked_until = 0, None
    hours = get_settings().session_hours
    token = secrets.token_urlsafe(32)
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    db.add(AuthSession(token_hash=_digest(token), user_id=user.id, expires_at=now + timedelta(hours=hours)))
    audit(db, user, "auth.login")
    db.commit()
    response.set_cookie(COOKIE, token, max_age=hours * 3600, httponly=True, secure=get_settings().cookie_secure, samesite="strict")
    return user


@router.post("/logout", status_code=204)
def logout(response: Response, db: Db, presales_session: Annotated[str | None, Cookie()] = None) -> None:
    if presales_session:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == _digest(presales_session)))
        db.commit()
    response.delete_cookie(COOKIE)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user
