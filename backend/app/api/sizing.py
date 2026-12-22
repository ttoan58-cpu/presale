from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.auth import CurrentUser, Db, Editor, audit
from app.api.projects import get_project, get_scenario, writable_project
from app.core.engine import Outcome, all_formulas, get_formula
from app.models import Calculation, Project, Scenario, User
from app.modules.server.virtualization_v1_0_0 import DEFAULT_RATIO, DEFAULTS, ServerInput
from app.reporting.server_xlsx import build_workbook

router = APIRouter(tags=["sizing"])

SERVER_FORMULA = "server.virtualization"


class CalculationRef(BaseModel):
    id: uuid.UUID
    revision: int
    formula_version: str
    created_at: datetime
    created_by: str
    hosts: int | None
    warning_count: int
    error_count: int


class CalculationOut(BaseModel):
    id: uuid.UUID
    scenario_id: uuid.UUID
    revision: int
    created_at: datetime
    raw_input: dict[str, Any]
    outcome: Outcome


class Verification(BaseModel):
    reproducible: bool
    formula_version: str


def _out(calc: Calculation) -> CalculationOut:
    return CalculationOut.model_validate(calc, from_attributes=True)


def _owned(db: Db, user: CurrentUser, calculation_id: uuid.UUID) -> tuple[Calculation, Scenario, Project]:
    calc = db.get(Calculation, calculation_id)
    if not calc:
        raise HTTPException(404, "Không tìm thấy lần tính này.")
    scenario = db.get(Scenario, calc.scenario_id)
    return calc, scenario, get_project(db, user, scenario.project_id)


@router.get("/formulas")
def list_formulas(_: CurrentUser) -> list[dict[str, Any]]:
    return [f.model_dump(exclude={"input_model", "run"}) | {"checksum": f.checksum, "input_schema": f.input_model.model_json_schema()} for f in all_formulas()]


@router.get("/sizing/server/defaults")
def server_defaults(_: CurrentUser) -> dict[str, dict[str, Any]]:
    """What an empty field will become, so the form can show it before calculating."""
    keys = ("value", "unit", "label", "rationale", "source")
    return {field: dict(zip(keys, row, strict=True)) for field, row in DEFAULTS.items()} | {"vcpu_per_core": {"value": DEFAULT_RATIO, "unit": "vCPU/core"}}


@router.post("/sizing/server", response_model=Outcome)
def preview_server(body: ServerInput, _: CurrentUser) -> Outcome:
    return get_formula(SERVER_FORMULA).run(body)


@router.post("/scenarios/{scenario_id}/calculations/server", response_model=CalculationOut, status_code=201)
def calculate_server(scenario_id: uuid.UUID, body: ServerInput, db: Db, user: Editor) -> CalculationOut:
    scenario = get_scenario(db, user, scenario_id)
    writable_project(db, user, scenario.project_id)
    formula = get_formula(SERVER_FORMULA)
    outcome = formula.run(body)
    # Lock the scenario so two people calculating at once get different revisions.
    db.execute(select(Scenario.id).where(Scenario.id == scenario.id).with_for_update())
    last = db.scalar(select(func.max(Calculation.revision)).where(Calculation.scenario_id == scenario.id, Calculation.domain == "server"))
    calc = Calculation(
        scenario_id=scenario.id,
        domain="server",
        revision=(last or 0) + 1,
        formula_id=formula.id,
        formula_version=formula.version,
        formula_checksum=formula.checksum,
        raw_input=body.model_dump(mode="json"),
        outcome=outcome.model_dump(mode="json"),
        created_by=user.id,
    )
    db.add(calc)
    audit(db, user, "calculation.create", scenario.project_id, scenario=scenario.name, revision=calc.revision, formula=f"{formula.id} {formula.version}")
    db.commit()
    return _out(calc)


@router.get("/scenarios/{scenario_id}/calculations/server", response_model=list[CalculationRef])
def server_history(scenario_id: uuid.UUID, db: Db, user: CurrentUser):
    scenario = get_scenario(db, user, scenario_id)
    rows = db.execute(
        select(Calculation, User.name).join(User, User.id == Calculation.created_by).where(Calculation.scenario_id == scenario.id, Calculation.domain == "server").order_by(Calculation.revision.desc())
    )
    return [
        CalculationRef(
            id=c.id,
            revision=c.revision,
            formula_version=c.formula_version,
            created_at=c.created_at,
            created_by=name,
            hosts=(c.outcome["results"] or {}).get("hosts"),
            warning_count=len(c.outcome["warnings"]),
            error_count=len(c.outcome["errors"]),
        )
        for c, name in rows
    ]


@router.get("/calculations/{calculation_id}", response_model=CalculationOut)
def read_calculation(calculation_id: uuid.UUID, db: Db, user: CurrentUser):
    return _out(_owned(db, user, calculation_id)[0])


@router.post("/calculations/{calculation_id}/verify", response_model=Verification)
def verify_calculation(calculation_id: uuid.UUID, db: Db, user: CurrentUser):
    """Run the stored input again with the stored formula version and compare."""
    calc = _owned(db, user, calculation_id)[0]
    formula = get_formula(calc.formula_id, calc.formula_version)
    again = formula.run(formula.input_model(**calc.raw_input)).model_dump(mode="json")
    return Verification(reproducible=again == calc.outcome, formula_version=calc.formula_version)


@router.get("/calculations/{calculation_id}/export.xlsx")
def export_calculation(calculation_id: uuid.UUID, db: Db, user: CurrentUser) -> Response:
    calc, scenario, project = _owned(db, user, calculation_id)
    author = db.get(User, calc.created_by)
    content = build_workbook(Outcome.model_validate(calc.outcome), project.name, project.customer, scenario.name, calc.revision, calc.created_at, author.name)
    audit(db, user, "calculation.export", project.id, scenario=scenario.name, revision=calc.revision)
    db.commit()
    plain = unicodedata.normalize("NFKD", f"{project.name}-{scenario.name}".replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore").decode()
    filename = re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-")[:80] or "sizing"
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}-server-r{calc.revision}.xlsx"'},
    )
