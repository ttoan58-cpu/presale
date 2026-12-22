from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Role(enum.StrEnum):
    admin = "admin"
    engineer = "engineer"
    reviewer = "reviewer"
    catalog_manager = "catalog_manager"
    viewer = "viewer"


class SiteKind(enum.StrEnum):
    dc = "dc"
    dr = "dr"
    branch = "branch"
    other = "other"


class RequirementStatus(enum.StrEnum):
    confirmed = "confirmed"
    assumed = "assumed"
    missing = "missing"
    not_applicable = "not_applicable"


class RequirementGroup(enum.StrEnum):
    business = "business"
    technical = "technical"
    availability = "availability"
    growth = "growth"


def text_enum(kind: type[enum.StrEnum]) -> Enum:
    """Stored as text with a CHECK constraint, which is easier to migrate than a PostgreSQL enum."""
    return Enum(kind, native_enum=False, create_constraint=True, length=32, name=kind.__name__.lower(), values_callable=lambda k: [m.value for m in k])


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True), dict[str, Any]: JSONB}


class Identified:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class User(Identified, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(text_enum(Role))
    active: Mapped[bool] = mapped_column(default=True)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None]


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]
    user: Mapped[User] = relationship(lazy="joined")


class Project(Identified, Base):
    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(200))
    customer: Mapped[str] = mapped_column(String(200), default="")
    end_user: Mapped[str] = mapped_column(String(200), default="")
    integrator: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    archived_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


class ProjectMember(Base):
    __tablename__ = "project_members"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)


class ProjectSite(Identified, Base):
    __tablename__ = "project_sites"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[SiteKind] = mapped_column(text_enum(SiteKind))


class Requirement(Identified, Base):
    __tablename__ = "requirements"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    group: Mapped[RequirementGroup] = mapped_column(text_enum(RequirementGroup))
    title: Mapped[str] = mapped_column(String(300))
    value: Mapped[str] = mapped_column(Text, default="")
    unit: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[RequirementStatus] = mapped_column(text_enum(RequirementStatus))
    rationale: Mapped[str] = mapped_column(Text, default="")


class Scenario(Identified, Base):
    __tablename__ = "scenarios"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    archived_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


class FormulaVersion(Base):
    """What was released, and when. The maths itself lives in code."""

    __tablename__ = "formula_versions"

    formula_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    version: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    checksum: Mapped[str] = mapped_column(String(64))
    released_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Calculation(Identified, Base):
    """One immutable run. A database trigger refuses UPDATE."""

    __tablename__ = "calculations"
    __table_args__ = (UniqueConstraint("scenario_id", "domain", "revision"),)

    scenario_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"))
    domain: Mapped[str] = mapped_column(String(40))
    revision: Mapped[int] = mapped_column(Integer)
    formula_id: Mapped[str] = mapped_column(String(120))
    formula_version: Mapped[str] = mapped_column(String(20))
    formula_checksum: Mapped[str] = mapped_column(String(64))
    raw_input: Mapped[dict[str, Any]]
    outcome: Mapped[dict[str, Any]]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_project_at", "project_id", "at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(60))
    detail: Mapped[dict[str, Any]]
