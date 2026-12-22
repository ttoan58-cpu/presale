"""Shared sizing engine: formula registry, trace, assumptions and findings.

Domain modules register one `Formula` per version. A released version is never
edited: change the maths by adding a new version, so old calculations can always
be run again with the version they were made with.
"""

from __future__ import annotations

import hashlib
import inspect
import math
from collections.abc import Callable
from fractions import Fraction
from types import ModuleType
from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["error", "warning"]


def exact(value: float | str | Fraction) -> Fraction:
    """Convert to an exact fraction through the decimal text the user typed.

    Binary floats would turn 100 × 1.1 into 110.00000000000001 and make a
    ceiling return 111.
    """
    return value if isinstance(value, Fraction) else Fraction(str(value))


def ceil(value: Fraction) -> int:
    return math.ceil(value)


def number(value: Fraction | int, digits: int = 4) -> int | float:
    """Plain JSON number for display; never fed back into a calculation."""
    value = Fraction(value)
    return int(value) if value.denominator == 1 else round(float(value), digits)


class TraceStep(BaseModel):
    key: str
    label: str
    expression: str
    substitution: str
    value: int | float
    unit: str


class Finding(BaseModel):
    code: str
    severity: Severity
    message: str
    field: str | None = None


class AssumptionUsed(BaseModel):
    field: str
    label: str
    value: int | float
    unit: str
    rationale: str
    source: str | None = None


class Check(BaseModel):
    code: str
    label: str
    status: Literal["pass", "fail", "warn", "not_evaluated"]
    detail: str


class Outcome(BaseModel):
    formula_id: str
    formula_version: str
    normalized_input: dict[str, Any]
    results: dict[str, Any] | None
    warnings: list[Finding] = Field(default_factory=list)
    errors: list[Finding] = Field(default_factory=list)
    assumptions: list[AssumptionUsed] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    trace: list[TraceStep] = Field(default_factory=list)


class Formula(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    id: str
    version: str
    name: str
    owner: str
    description: str
    rounding: str
    sources: list[str]
    input_model: type[BaseModel]
    run: Callable[[Any], Outcome]
    parts: tuple[ModuleType, ...] = ()
    """Every module of a formula split over several files, so the checksum covers all of them."""

    @property
    def checksum(self) -> str:
        source = "".join(inspect.getsource(m) for m in self.parts or (inspect.getmodule(self.run),))
        return hashlib.sha256(source.replace("\r\n", "\n").encode()).hexdigest()


class FormulaNotFound(LookupError):
    pass


_registry: dict[tuple[str, str], Formula] = {}
_latest: dict[str, str] = {}


def register(formula: Formula) -> None:
    """Register a version. The last one registered for an id is the current one."""
    key = (formula.id, formula.version)
    if key in _registry:
        raise ValueError(f"Formula {formula.id} {formula.version} is already registered")
    _registry[key] = formula
    _latest[formula.id] = formula.version


def get_formula(formula_id: str, version: str | None = None) -> Formula:
    try:
        return _registry[(formula_id, version or _latest[formula_id])]
    except KeyError as exc:
        raise FormulaNotFound(f"{formula_id} {version or ''}".strip()) from exc


def all_formulas() -> list[Formula]:
    return list(_registry.values())
