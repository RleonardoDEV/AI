"""Cuerpos con los que se crean o cambian elementos de un proyecto.

Los usan la API y las propuestas del copiloto: lo que propone un modelo pasa por la
misma validación que lo que escribe una persona.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.domain import Level, RegisterKind, RegisterStatus, RiskStatus, TaskStatus

Label = Annotated[str, StringConstraints(max_length=80)]
Person = Annotated[str, StringConstraints(max_length=120)]
TitleText = Annotated[str, StringConstraints(min_length=1, max_length=240)]
LongText = Annotated[str, StringConstraints(max_length=8000)]
Key = Annotated[str, StringConstraints(min_length=1, max_length=40)]
Hours = Annotated[float, Field(ge=0, le=1_000_000)]
Percent = Annotated[float, Field(ge=0, le=100)]
Amount = Annotated[float, Field(ge=-1e12, le=1e12)]
Audience = Annotated[str, StringConstraints(max_length=120)]
ReportTitle = Annotated[str, StringConstraints(min_length=1, max_length=200)]
# Días de los que un informe cuenta las novedades.
ReportDays = Annotated[int, Field(ge=1, le=92)]


class Input(BaseModel):
    """Cuerpo de una petición. Un campo desconocido es un error, no se ignora."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CheckItem(Input):
    text: Annotated[str, StringConstraints(min_length=1, max_length=240)]
    done: bool = False


class TaskFields(Input):
    description: LongText | None = None
    phase: Label | None = None
    owner: Person | None = None
    priority: Level | None = None
    planned_start: dt.date | None = None
    planned_end: dt.date | None = None
    actual_start: dt.date | None = None
    actual_end: dt.date | None = None
    progress_pct: Percent | None = None
    estimated_hours: Hours | None = None
    actual_hours: Hours | None = None
    blocked_since: dt.date | None = None
    blocked_reason: Annotated[str, StringConstraints(max_length=240)] | None = None


class TaskIn(TaskFields):
    title: TitleText
    key: Key | None = None
    status: TaskStatus = TaskStatus.NOT_STARTED
    milestone: bool = False
    critical: bool = False
    depends_on: list[Key] = Field(default_factory=list, max_length=50)
    checklist: list[CheckItem] = Field(default_factory=list, max_length=50)


class TaskPatch(TaskFields):
    title: TitleText | None = None
    status: TaskStatus | None = None
    milestone: bool | None = None
    critical: bool | None = None
    depends_on: list[Key] | None = Field(default=None, max_length=50)
    checklist: list[CheckItem] | None = Field(default=None, max_length=50)
    position: float | None = None


class RiskFields(Input):
    category: Label | None = None
    probability: Level | None = None
    impact: Level | None = None
    owner: Person | None = None
    mitigation: LongText | None = None
    identified_on: dt.date | None = None
    due_date: dt.date | None = None


class RiskIn(RiskFields):
    description: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    status: RiskStatus = RiskStatus.OPEN


class RiskPatch(RiskFields):
    description: Annotated[str, StringConstraints(min_length=1, max_length=2000)] | None = None
    status: RiskStatus | None = None


class RegisterFields(Input):
    detail: LongText | None = None
    severity: Level | None = None
    owner: Person | None = None
    raised_on: dt.date | None = None
    due_date: dt.date | None = None
    closed_on: dt.date | None = None
    impact_days: Annotated[float, Field(ge=-1000, le=1000)] | None = None
    impact_cost: Amount | None = None


class RegisterIn(RegisterFields):
    kind: RegisterKind
    title: TitleText
    status: RegisterStatus = RegisterStatus.OPEN
    from_customer: bool = False


class RegisterPatch(RegisterFields):
    title: TitleText | None = None
    status: RegisterStatus | None = None
    from_customer: bool | None = None


class ReportIn(Input):
    template: Annotated[str, StringConstraints(max_length=40)]
    # Uno para un informe de proyecto. Vacío = todos los que puede ver quien lo pide.
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    # Sin valor, los de la plantilla.
    title: ReportTitle | None = None
    audience: Audience | None = None
    days: ReportDays | None = None
