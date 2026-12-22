from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from sqlalchemy import text

import app.modules
from app.api import auth, projects, sizing, users
from app.api.auth import Db
from app.core.engine import all_formulas
from app.db import session_factory
from app.models import FormulaVersion


def sync_formulas() -> None:
    """Record new versions and refuse to start if a released one was edited."""
    with session_factory()() as db:
        # Serialise workers that start together.
        db.execute(text("SELECT pg_advisory_xact_lock(724001)"))
        for formula in all_formulas():
            known = db.get(FormulaVersion, (formula.id, formula.version))
            if known is None:
                db.add(FormulaVersion(formula_id=formula.id, version=formula.version, name=formula.name, checksum=formula.checksum))
            elif known.checksum != formula.checksum:
                raise RuntimeError(f"Formula {formula.id} {formula.version} changed after release. Add a new version instead.")
        db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    sync_formulas()
    yield


app = FastAPI(title="Presales Sizing API", version="0.1.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)

v1 = APIRouter(prefix="/api/v1")
for module in (auth, users, projects, sizing):
    v1.include_router(module.router)


@v1.get("/health", tags=["system"])
def health(db: Db) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


app.include_router(v1)
