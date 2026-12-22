import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.api.auth import CurrentUser, Db, Editor, audit
from app.models import (
    AuditLog,
    Calculation,
    Project,
    ProjectMember,
    ProjectSite,
    Requirement,
    RequirementGroup,
    RequirementStatus,
    Role,
    Scenario,
    SiteKind,
    User,
)

router = APIRouter(tags=["projects"])


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    customer: str = Field(default="", max_length=200)
    end_user: str = Field(default="", max_length=200)
    integrator: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=10_000)


class ProjectOut(ProjectIn, Out):
    id: uuid.UUID
    created_at: datetime
    archived_at: datetime | None


class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: SiteKind


class SiteOut(SiteIn, Out):
    id: uuid.UUID


class RequirementIn(BaseModel):
    group: RequirementGroup
    title: str = Field(min_length=1, max_length=300)
    value: str = Field(default="", max_length=5000)
    unit: str = Field(default="", max_length=40)
    status: RequirementStatus
    rationale: str = Field(default="", max_length=5000)


class RequirementOut(RequirementIn, Out):
    id: uuid.UUID


class ScenarioIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10_000)


class ScenarioOut(ScenarioIn, Out):
    id: uuid.UUID
    project_id: uuid.UUID
    created_at: datetime


class ScenarioSummary(ScenarioOut):
    """Latest totals, so scenarios can be compared side by side."""

    revision: int | None = None
    domain: str | None = None
    results: dict[str, Any] | None = None
    warning_count: int = 0
    error_count: int = 0


class MemberIn(BaseModel):
    email: str = Field(max_length=254)


class MemberOut(Out):
    id: uuid.UUID
    name: str
    email: str


class AuditOut(BaseModel):
    at: datetime
    user: str | None
    action: str
    detail: dict[str, Any]


def get_project(db: Session, user: User, project_id: uuid.UUID) -> Project:
    """404 for both missing and forbidden, so ids cannot be probed."""
    project = db.get(Project, project_id)
    if not project or (user.role != Role.admin and not db.get(ProjectMember, (project_id, user.id))):
        raise HTTPException(404, "Không tìm thấy dự án.")
    return project


def writable_project(db: Session, user: User, project_id: uuid.UUID) -> Project:
    project = get_project(db, user, project_id)
    if project.archived_at:
        raise HTTPException(409, "Dự án đã lưu trữ. Hãy mở lại trước khi sửa.")
    return project


def get_scenario(db: Session, user: User, scenario_id: uuid.UUID) -> Scenario:
    scenario = db.get(Scenario, scenario_id)
    if not scenario or scenario.archived_at:
        raise HTTPException(404, "Không tìm thấy phương án.")
    get_project(db, user, scenario.project_id)
    return scenario


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Db, user: CurrentUser, archived: bool = False):
    query = select(Project).where(Project.archived_at.is_not(None) if archived else Project.archived_at.is_(None))
    if user.role != Role.admin:
        query = query.join(ProjectMember).where(ProjectMember.user_id == user.id)
    return db.scalars(query.order_by(Project.created_at.desc())).all()


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, db: Db, user: Editor):
    project = Project(**body.model_dump(), created_by=user.id)
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=user.id))
    audit(db, user, "project.create", project.id, name=project.name)
    db.commit()
    return project


@router.get("/projects/{project_id}", response_model=ProjectOut)
def read_project(project_id: uuid.UUID, db: Db, user: CurrentUser):
    return get_project(db, user, project_id)


@router.put("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: uuid.UUID, body: ProjectIn, db: Db, user: Editor):
    project = writable_project(db, user, project_id)
    changes = {k: [getattr(project, k), v] for k, v in body.model_dump().items() if getattr(project, k) != v}
    for key, (_, value) in changes.items():
        setattr(project, key, value)
    if changes:
        audit(db, user, "project.update", project.id, changes=changes)
    db.commit()
    return project


@router.post("/projects/{project_id}/archive", response_model=ProjectOut)
def archive_project(project_id: uuid.UUID, db: Db, user: Editor, archived: bool = True):
    project = get_project(db, user, project_id)
    project.archived_at = datetime.now(UTC) if archived else None
    audit(db, user, "project.archive" if archived else "project.restore", project.id)
    db.commit()
    return project


@router.get("/projects/{project_id}/members", response_model=list[MemberOut])
def list_members(project_id: uuid.UUID, db: Db, user: CurrentUser):
    get_project(db, user, project_id)
    return db.scalars(select(User).join(ProjectMember).where(ProjectMember.project_id == project_id).order_by(User.name)).all()


@router.post("/projects/{project_id}/members", response_model=MemberOut, status_code=201)
def add_member(project_id: uuid.UUID, body: MemberIn, db: Db, user: Editor):
    get_project(db, user, project_id)
    member = db.scalar(select(User).where(User.email == body.email.strip().lower(), User.active))
    if not member:
        raise HTTPException(404, "Chưa có tài khoản với email này.")
    if not db.get(ProjectMember, (project_id, member.id)):
        db.add(ProjectMember(project_id=project_id, user_id=member.id))
        audit(db, user, "member.add", project_id, member=str(member.id))
        db.commit()
    return member


@router.delete("/projects/{project_id}/members/{user_id}", status_code=204)
def remove_member(project_id: uuid.UUID, user_id: uuid.UUID, db: Db, user: Editor):
    get_project(db, user, project_id)
    member = db.get(ProjectMember, (project_id, user_id))
    if member:
        db.delete(member)
        audit(db, user, "member.remove", project_id, member=str(user_id))
        db.commit()


@router.get("/projects/{project_id}/audit", response_model=list[AuditOut])
def project_audit(project_id: uuid.UUID, db: Db, user: CurrentUser):
    get_project(db, user, project_id)
    rows = db.execute(
        select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.user_id).where(AuditLog.project_id == project_id).order_by(AuditLog.id.desc()).limit(100)
    )
    return [AuditOut(at=log.at, user=name, action=log.action, detail=log.detail) for log, name in rows]


# Sites and requirements share the same create / list / update / delete shape.
def _crud(path: str, model: type, body_type: type[BaseModel], out_type: type[BaseModel], label: str) -> None:
    def find(db: Session, project_id: uuid.UUID, item_id: uuid.UUID):
        item = db.get(model, item_id)
        if not item or item.project_id != project_id:
            raise HTTPException(404, "Không tìm thấy mục này.")
        return item

    @router.get(f"/projects/{{project_id}}/{path}", response_model=list[out_type], name=f"list_{path}")
    def list_items(project_id: uuid.UUID, db: Db, user: CurrentUser):
        get_project(db, user, project_id)
        return db.scalars(select(model).where(model.project_id == project_id).order_by(model.created_at)).all()

    @router.post(f"/projects/{{project_id}}/{path}", response_model=out_type, status_code=201, name=f"create_{label}")
    def create_item(project_id: uuid.UUID, body: body_type, db: Db, user: Editor):
        writable_project(db, user, project_id)
        item = model(**body.model_dump(), project_id=project_id)
        db.add(item)
        audit(db, user, f"{label}.create", project_id, value=body.model_dump(mode="json"))
        db.commit()
        return item

    @router.put(f"/projects/{{project_id}}/{path}/{{item_id}}", response_model=out_type, name=f"update_{label}")
    def update_item(project_id: uuid.UUID, item_id: uuid.UUID, body: body_type, db: Db, user: Editor):
        writable_project(db, user, project_id)
        item = find(db, project_id, item_id)
        before = body_type.model_validate(item, from_attributes=True).model_dump(mode="json")
        for key, value in body.model_dump().items():
            setattr(item, key, value)
        audit(db, user, f"{label}.update", project_id, id=str(item_id), before=before, after=body.model_dump(mode="json"))
        db.commit()
        return item

    @router.delete(f"/projects/{{project_id}}/{path}/{{item_id}}", status_code=204, name=f"delete_{label}")
    def delete_item(project_id: uuid.UUID, item_id: uuid.UUID, db: Db, user: Editor):
        writable_project(db, user, project_id)
        item = find(db, project_id, item_id)
        audit(db, user, f"{label}.delete", project_id, value=body_type.model_validate(item, from_attributes=True).model_dump(mode="json"))
        db.delete(item)
        db.commit()


_crud("sites", ProjectSite, SiteIn, SiteOut, "site")
_crud("requirements", Requirement, RequirementIn, RequirementOut, "requirement")


def _dossier_summary(results: dict[str, Any]) -> dict[str, Any]:
    """The few totals the comparison table shows, instead of the whole dossier."""
    sites = results["onprem"]
    keys = ("hosts", "gpu_hosts", "racks", "power_kw")
    return {"level": results["level"], "cloud": results["cloud"]["total"], "onprem": {k: round(sum(s[k] for s in sites), 2) for k in keys}}


@router.get("/projects/{project_id}/scenarios", response_model=list[ScenarioSummary])
def list_scenarios(project_id: uuid.UUID, db: Db, user: CurrentUser):
    get_project(db, user, project_id)
    scenarios = db.scalars(select(Scenario).where(Scenario.project_id == project_id, Scenario.archived_at.is_(None)).order_by(Scenario.created_at)).all()
    latest = db.scalars(
        select(Calculation)
        .where(Calculation.scenario_id.in_([s.id for s in scenarios]))
        .ext(distinct_on(Calculation.scenario_id, Calculation.domain))
        .order_by(Calculation.scenario_id, Calculation.domain, Calculation.revision.desc())
    )
    by_scenario: dict[tuple[uuid.UUID, str], Calculation] = {(c.scenario_id, c.domain): c for c in latest}
    out = []
    for scenario in scenarios:
        summary = ScenarioSummary.model_validate(scenario)
        # A dossier covers the whole system, so it speaks for the scenario when there is one.
        dossier = by_scenario.get((scenario.id, "dossier"))
        calc = dossier or by_scenario.get((scenario.id, "server"))
        if calc:
            outcome = calc.outcome
            summary.revision, summary.domain = calc.revision, calc.domain
            summary.warning_count, summary.error_count = len(outcome["warnings"]), len(outcome["errors"])
            summary.results = _dossier_summary(outcome["results"]) if dossier else outcome["results"]
        out.append(summary)
    return out


@router.post("/projects/{project_id}/scenarios", response_model=ScenarioOut, status_code=201)
def create_scenario(project_id: uuid.UUID, body: ScenarioIn, db: Db, user: Editor):
    writable_project(db, user, project_id)
    scenario = Scenario(**body.model_dump(), project_id=project_id, created_by=user.id)
    db.add(scenario)
    db.flush()
    audit(db, user, "scenario.create", project_id, id=str(scenario.id), name=scenario.name)
    db.commit()
    return scenario


@router.get("/scenarios/{scenario_id}", response_model=ScenarioOut)
def read_scenario(scenario_id: uuid.UUID, db: Db, user: CurrentUser):
    return get_scenario(db, user, scenario_id)


@router.put("/scenarios/{scenario_id}", response_model=ScenarioOut)
def update_scenario(scenario_id: uuid.UUID, body: ScenarioIn, db: Db, user: Editor):
    scenario = get_scenario(db, user, scenario_id)
    writable_project(db, user, scenario.project_id)
    audit(db, user, "scenario.update", scenario.project_id, id=str(scenario.id), before=scenario.name, after=body.name)
    scenario.name, scenario.description = body.name, body.description
    db.commit()
    return scenario


@router.post("/scenarios/{scenario_id}/archive", status_code=204)
def archive_scenario(scenario_id: uuid.UUID, db: Db, user: Editor):
    scenario = get_scenario(db, user, scenario_id)
    writable_project(db, user, scenario.project_id)
    scenario.archived_at = datetime.now(UTC)
    audit(db, user, "scenario.archive", scenario.project_id, id=str(scenario.id), name=scenario.name)
    db.commit()


@router.post("/scenarios/{scenario_id}/clone", response_model=ScenarioOut, status_code=201)
def clone_scenario(scenario_id: uuid.UUID, body: ScenarioIn, db: Db, user: Editor):
    """Copy a scenario with the latest calculation of each domain as revision 1."""
    source = get_scenario(db, user, scenario_id)
    writable_project(db, user, source.project_id)
    copy = Scenario(**body.model_dump(), project_id=source.project_id, created_by=user.id)
    db.add(copy)
    db.flush()
    latest = db.scalars(
        select(Calculation).where(Calculation.scenario_id == source.id).ext(distinct_on(Calculation.domain)).order_by(Calculation.domain, Calculation.revision.desc())
    )
    for calc in latest.all():
        kept = {c: getattr(calc, c) for c in ("domain", "formula_id", "formula_version", "formula_checksum", "raw_input", "outcome")}
        db.add(Calculation(**kept, scenario_id=copy.id, revision=1, created_by=user.id))
    audit(db, user, "scenario.clone", source.project_id, source=str(source.id), id=str(copy.id), name=copy.name)
    db.commit()
    return copy
