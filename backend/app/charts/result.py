"""Datos de un gráfico ya calculado.

Es lo único que ven los renderizadores: la web, el PDF, PowerPoint y Excel
dibujan a partir de aquí. Un informe lo guarda tal cual, congelado.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from app.charts.fields import FieldKind, Tone
from app.charts.spec import ChartType, Grain
from app.schemas.domain import ClaimType, HealthStatus


class Axis(BaseModel):
    label: str
    kind: Literal["category", "time", "number"]
    unit: str | None = None
    grain: Grain | None = None


class Category(BaseModel):
    key: str
    label: str
    tone: Tone | None = None
    # Posición de color cuando cada categoría es una parte (0-7).
    slot: int | None = None
    date: dt.date | None = None


class Series(BaseModel):
    key: str
    label: str
    tone: Tone | None = None
    # Color categórico (0-7). Sigue a la entidad: filtrar no la repinta.
    slot: int | None = None
    values: list[float | None]


class Point(BaseModel):
    key: str
    label: str
    x: float
    y: float


class Column(BaseModel):
    key: str
    label: str
    kind: FieldKind
    unit: str = "count"


class Cell(BaseModel):
    value: str | float | bool | None = None
    label: str | None = None
    tone: Tone | None = None


class TrendPoint(BaseModel):
    label: str
    value: float | None


class Stat(BaseModel):
    value: float | None
    previous: float | None = None
    delta: float | None = None
    # up: más es mejor. Vacío si el sentido no está definido.
    direction: Literal["up", "down"] | None = None
    status: HealthStatus | None = None
    trend: list[TrendPoint] = Field(default_factory=list)


class Reference(BaseModel):
    value: float
    label: str
    axis: Literal["x", "y"] = "y"
    # Se enseña aunque los datos queden lejos: lo que importa es cuánto falta para llegar.
    is_key: bool = False


class ChartData(BaseModel):
    type: ChartType
    title: str
    subtitle: str | None = None
    x: Axis | None = None
    y: Axis | None = None
    # Qué distingue a las series (o a las filas de un mapa de calor).
    group: Axis | None = None
    categories: list[Category] = Field(default_factory=list)
    series: list[Series] = Field(default_factory=list)
    points: list[Point] = Field(default_factory=list)
    columns: list[Column] = Field(default_factory=list)
    rows: list[list[Cell]] = Field(default_factory=list)
    stat: Stat | None = None
    references: list[Reference] = Field(default_factory=list)
    stacked: bool = False
    # Cada valor es una foto o una proporción: sumarlos no significa nada.
    is_level: bool = False
    currency: str = "EUR"
    row_count: int = 0
    claim: ClaimType = ClaimType.FACT
    source: str = ""
    notes: list[str] = Field(default_factory=list)
    as_of: dt.date

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_empty(self) -> bool:
        if self.stat is not None:
            return self.stat.value is None
        if self.row_count == 0:
            # Una escala completa a cero sin un solo registro no dice nada.
            return True
        if self.type in (ChartType.TABLE, ChartType.LIST):
            return not self.rows
        if self.type is ChartType.SCATTER:
            return not self.points
        return not any(v is not None for s in self.series for v in s.values)
