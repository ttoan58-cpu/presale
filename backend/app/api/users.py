import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.api.auth import Admin, Db, UserOut, audit, hasher
from app.models import AuthSession, Role, User

router = APIRouter(prefix="/users", tags=["users"])


class UserIn(BaseModel):
    email: str = Field(max_length=254, pattern=r"^\s*[^@\s]+@[^@\s]+\s*$")
    name: str = Field(min_length=1, max_length=120)
    role: Role
    password: str = Field(min_length=12, max_length=200)

    @field_validator("email")
    @classmethod
    def lower(cls, value: str) -> str:
        return value.strip().lower()


class UserPatch(BaseModel):
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=200)


@router.get("", response_model=list[UserOut])
def list_users(db: Db, _: Admin):
    return db.scalars(select(User).order_by(User.name)).all()


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserIn, db: Db, admin: Admin):
    user = User(email=body.email, name=body.name, role=body.role, password_hash=hasher.hash(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "Email này đã có tài khoản.") from exc
    audit(db, admin, "user.create", target=str(user.id), role=body.role)
    db.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserPatch, db: Db, admin: Admin):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "Không tìm thấy tài khoản.")
    if user.id == admin.id and (body.active is False or body.role not in (None, Role.admin)):
        raise HTTPException(409, "Bạn không thể tự khoá hoặc hạ quyền tài khoản của mình.")
    if body.role is not None:
        user.role = body.role
    if body.active is not None:
        user.active = body.active
    if body.password:
        user.password_hash = hasher.hash(body.password)
    if body.password or body.active is False:
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    audit(db, admin, "user.update", target=str(user.id), role=body.role, active=body.active, password_changed=bool(body.password))
    db.commit()
    return user
