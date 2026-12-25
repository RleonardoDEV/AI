"""Cuerpos para crear y cambiar objetivos."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.schemas.inputs import Amount, Input, Key, LongText

MAX_RESULTS = 8
_MAX_DAYS = 3 * 366

GoalName = Annotated[str, StringConstraints(min_length=1, max_length=160)]
ResultName = Annotated[str, StringConstraints(min_length=1, max_length=160)]
ResultId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{4,32}$")]
# Las de un KPI más las que se cuentan a mano. Una probabilidad solo la da el pronóstico.
ManualUnit = Literal["pct", "points", "ratio", "currency", "hours", "days", "count", "number"]


class ResultIn(Input):
    """Resultado clave. Con `kpi` se mide solo; sin él, alguien anota el valor."""

    # Al cambiar un objetivo, qué resultado es. Sin valor, uno nuevo.
    id: ResultId | None = None
    name: ResultName | None = None
    kpi: Key | None = None
    unit: ManualUnit | None = None
    # Con un KPI, sin valor: lo que valía al empezar.
    start: Amount | None = None
    target: Amount

    @model_validator(mode="after")
    def _measurable(self) -> ResultIn:
        if self.kpi is not None:
            if self.unit is not None:
                raise ValueError("La unidad de un resultado con KPI es la del KPI.")
            return self
        if self.name is None:
            raise ValueError("Pon nombre al resultado o elige el KPI que lo mide.")
        if self.start is None:
            raise ValueError(f"Indica de qué valor parte «{self.name}».")
        if self.start == self.target:
            raise ValueError(f"El objetivo de «{self.name}» es igual al valor del que parte.")
        return self


Results = Annotated[list[ResultIn], Field(min_length=1, max_length=MAX_RESULTS)]
Projects = Annotated[list[uuid.UUID], Field(max_length=200)]


def check_period(starts_on: dt.date, ends_on: dt.date) -> None:
    if ends_on <= starts_on:
        raise ValueError("La fecha de fin tiene que ser posterior a la de inicio.")
    if (ends_on - starts_on).days > _MAX_DAYS:
        raise ValueError("El plazo de un objetivo no puede pasar de tres años.")


class GoalIn(Input):
    name: GoalName
    description: LongText | None = None
    # Sin valor, quien lo crea.
    owner_id: uuid.UUID | None = None
    starts_on: dt.date
    ends_on: dt.date
    # Con qué proyectos se calcula. Vacío = todos, también los que se creen después.
    project_ids: Projects = Field(default_factory=list)
    results: Results

    @model_validator(mode="after")
    def _period(self) -> GoalIn:
        check_period(self.starts_on, self.ends_on)
        return self


class GoalPatch(Input):
    """Solo lo enviado cambia. `version` es la que se estaba editando."""

    version: int
    name: GoalName | None = None
    description: LongText | None = None
    owner_id: uuid.UUID | None = None
    starts_on: dt.date | None = None
    ends_on: dt.date | None = None
    project_ids: Projects | None = None
    # Lista completa, en el orden en que se enseñan.
    results: Results | None = None


class ReadingIn(Input):
    id: ResultId
    value: Amount


class CheckIn(Input):
    """Valores anotados a mano. Volver a anotar el mismo día corrige lo anterior."""

    values: Annotated[list[ReadingIn], Field(min_length=1, max_length=MAX_RESULTS)]
    # Sin valor, hoy.
    on: dt.date | None = None
