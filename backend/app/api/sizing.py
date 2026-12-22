from __future__ import annotations

import json
import re
import unicodedata
import uuid
from datetime import datetime
from importlib.resources import files
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.auth import CurrentUser, Db, Editor, audit
from app.api.projects import get_project, get_scenario, writable_project
from app.core.engine import Outcome, all_formulas, get_formula
from app.models import Calculation, Project, Scenario, User
from app.modules.dossier.v1_0_0 import FORMULA_ID as DOSSIER_FORMULA
from app.modules.dossier.v1_0_0.inputs import DEFAULTS as DOSSIER_DEFAULTS
from app.modules.dossier.v1_0_0.inputs import LEGAL_BASIS, STORAGES, ZONES, Dossier
from app.modules.dossier.v1_0_0.level import CRITERIA, SOLUTIONS, required
from app.modules.server.virtualization_v1_0_0 import DEFAULT_RATIO, DEFAULTS, ServerInput
from app.reporting.dossier import diagrams, scene, workbook
from app.reporting.dossier.reader import UnreadableWorkbook, read_workbook
from app.reporting.server_xlsx import build_workbook

router = APIRouter(tags=["sizing"])

SERVER_FORMULA = "server.virtualization"
MAX_UPLOAD = 8 * 1024 * 1024
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
Offer = Literal["cloud", "onprem"]


class CalculationRef(BaseModel):
    id: uuid.UUID
    revision: int
    formula_version: str
    created_at: datetime
    created_by: str
    headline: str | None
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
    return [f.model_dump(exclude={"input_model", "run", "parts"}) | {"checksum": f.checksum, "input_schema": f.input_model.model_json_schema()} for f in all_formulas()]


@router.get("/sizing/server/defaults")
def server_defaults(_: CurrentUser) -> dict[str, dict[str, Any]]:
    """What an empty field will become, so the form can show it before calculating."""
    keys = ("value", "unit", "label", "rationale", "source")
    return {field: dict(zip(keys, row, strict=True)) for field, row in DEFAULTS.items()} | {"vcpu_per_core": {"value": DEFAULT_RATIO, "unit": "vCPU/core"}}


@router.post("/sizing/server", response_model=Outcome)
def preview_server(body: ServerInput, _: CurrentUser) -> Outcome:
    return get_formula(SERVER_FORMULA).run(body)


@router.get("/sizing/dossier/options")
def dossier_options(_: CurrentUser) -> dict[str, Any]:
    """Everything the dossier form needs to label its choices and show what an empty field becomes."""
    keys = ("value", "unit", "label", "rationale", "section")
    return {
        "defaults": {field: dict(zip(keys, row, strict=True)) for field, row in DOSSIER_DEFAULTS.items()},
        "criteria": {key: {"level": lv, "label": label, "article": article} for key, (lv, label, article) in CRITERIA.items()},
        "solutions": {key: name for key, (name, _) in SOLUTIONS.items()},
        "required": {str(lv): required(lv) for lv in range(1, 6)},
        "zones": {key: name for key, (name, _) in ZONES.items()},
        "storages": STORAGES,
        "legal_basis": LEGAL_BASIS,
        "example": json.loads((files("app") / "assets" / "example.json").read_text("utf-8")),
    }


@router.post("/sizing/dossier", response_model=Outcome)
def preview_dossier(body: Dossier, _: CurrentUser) -> Outcome:
    return get_formula(DOSSIER_FORMULA).run(body)


async def _upload(request: Request) -> bytes:
    content = bytearray()
    async for chunk in request.stream():
        content += chunk
        if len(content) > MAX_UPLOAD:
            raise HTTPException(413, "File quá lớn, tối đa 8 MB.")
    return bytes(content)


@router.post("/sizing/dossier/import")
def import_dossier(_: CurrentUser, content: Annotated[bytes, Depends(_upload)]) -> dict[str, Any]:
    """Read a machine list out of an uploaded .xlsx. Nothing is stored until the user calculates."""
    try:
        return read_workbook(content)
    except UnreadableWorkbook as exc:
        raise HTTPException(400, str(exc)) from exc


def _store(db: Db, user: User, scenario_id: uuid.UUID, domain: str, formula_id: str, body: BaseModel) -> CalculationOut:
    scenario = get_scenario(db, user, scenario_id)
    writable_project(db, user, scenario.project_id)
    formula = get_formula(formula_id)
    outcome = formula.run(body)
    # Lock the scenario so two people calculating at once get different revisions.
    db.execute(select(Scenario.id).where(Scenario.id == scenario.id).with_for_update())
    last = db.scalar(select(func.max(Calculation.revision)).where(Calculation.scenario_id == scenario.id, Calculation.domain == domain))
    calc = Calculation(
        scenario_id=scenario.id,
        domain=domain,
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


@router.post("/scenarios/{scenario_id}/calculations/server", response_model=CalculationOut, status_code=201)
def calculate_server(scenario_id: uuid.UUID, body: ServerInput, db: Db, user: Editor) -> CalculationOut:
    return _store(db, user, scenario_id, "server", SERVER_FORMULA, body)


@router.post("/scenarios/{scenario_id}/calculations/dossier", response_model=CalculationOut, status_code=201)
def calculate_dossier(scenario_id: uuid.UUID, body: Dossier, db: Db, user: Editor) -> CalculationOut:
    return _store(db, user, scenario_id, "dossier", DOSSIER_FORMULA, body)


def _headline(domain: str, results: dict[str, Any] | None) -> str | None:
    if not results:
        return None
    if domain == "server":
        return f"{results['hosts']} server"
    return f"{sum(i['totals']['machines'] for i in results['items'])} máy, cấp độ {results['level']}"


@router.get("/scenarios/{scenario_id}/calculations/{domain}", response_model=list[CalculationRef])
def history(scenario_id: uuid.UUID, domain: Literal["server", "dossier"], db: Db, user: CurrentUser):
    scenario = get_scenario(db, user, scenario_id)
    rows = db.execute(
        select(Calculation, User.name).join(User, User.id == Calculation.created_by).where(Calculation.scenario_id == scenario.id, Calculation.domain == domain).order_by(Calculation.revision.desc())
    )
    return [
        CalculationRef(
            id=c.id,
            revision=c.revision,
            formula_version=c.formula_version,
            created_at=c.created_at,
            created_by=name,
            headline=_headline(domain, c.outcome["results"]),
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


def _download(content: bytes, media_type: str, project: Project, scenario: Scenario, ending: str) -> Response:
    plain = unicodedata.normalize("NFKD", f"{project.name}-{scenario.name}".replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore").decode()
    filename = re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-")[:80] or "sizing"
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}-{ending}"'})


@router.get("/calculations/{calculation_id}/export.xlsx")
def export_calculation(calculation_id: uuid.UUID, db: Db, user: CurrentUser, offer: Offer = "cloud") -> Response:
    """`offer` picks one of the two workbooks of a dossier; a server calculation has only one."""
    calc, scenario, project = _owned(db, user, calculation_id)
    outcome = Outcome.model_validate(calc.outcome)
    if calc.domain == "dossier":
        content, ending = workbook.build(outcome, offer), f"{offer}-r{calc.revision}.xlsx"
    else:
        author = db.get(User, calc.created_by)
        content = build_workbook(outcome, project.name, project.customer, scenario.name, calc.revision, calc.created_at, author.name)
        ending = f"server-r{calc.revision}.xlsx"
    audit(db, user, "calculation.export", project.id, scenario=scenario.name, revision=calc.revision)
    db.commit()
    return _download(content, XLSX, project, scenario, ending)


def _scenes(calc: Calculation, offer: Offer) -> dict[str, scene.Scene]:
    if calc.domain != "dossier":
        raise HTTPException(404, "Lần tính này không có sơ đồ.")
    return diagrams.scenes(calc.outcome["results"], calc.outcome["normalized_input"]["title"], offer)


@router.get("/calculations/{calculation_id}/diagram.drawio")
def export_diagram(calculation_id: uuid.UUID, db: Db, user: CurrentUser, offer: Offer = "cloud") -> Response:
    calc, scenario, project = _owned(db, user, calculation_id)
    content = scene.drawio(list(_scenes(calc, offer).values())).encode()
    return _download(content, "application/xml", project, scenario, f"{offer}-r{calc.revision}.drawio")


@router.get("/calculations/{calculation_id}/diagram.png")
def show_diagram(calculation_id: uuid.UUID, db: Db, user: CurrentUser, offer: Offer = "cloud", view: str = "zones") -> Response:
    drawing = _scenes(_owned(db, user, calculation_id)[0], offer).get(view)
    if not drawing:
        raise HTTPException(404, "Không có sơ đồ này.")
    # A calculation never changes, so the browser may keep its drawing.
    return Response(scene.png(drawing)[0], media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
