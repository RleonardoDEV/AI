"""Piezas de un informe.

Cada bloque guarda los datos ya calculados: lo que se envió no cambia aunque cambie
el proyecto. Junto a ellos va su receta, con la que se puede volver a calcular
mientras el informe sea un borrador.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.assistant.answer import Statement
from app.charts.result import ChartData, TrendPoint
from app.charts.spec import ChartSpec
from app.intelligence.kpi.catalog import KpiValue
from app.schemas.citations import CitationOut
from app.schemas.domain import ClaimType, HealthDimension, HealthStatus

Title = Annotated[str, StringConstraints(min_length=1, max_length=160, strip_whitespace=True)]
Body = Annotated[str, StringConstraints(max_length=6000, strip_whitespace=True)]
Width = Literal["full", "half"]
# De qué habla un informe: de un proyecto o de varios.
Scope = Literal["project", "portfolio"]
TopicKey = Annotated[str, StringConstraints(max_length=40)]


def new_id() -> str:
    return uuid.uuid4().hex[:10]


# ── Recetas ─────────────────────────────────────────────────────────────────
class _Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TopicRecipe(_Recipe):
    """Conclusiones sobre un tema, con su evidencia."""

    kind: Literal["topic"] = "topic"
    topic: TopicKey


class KpisRecipe(_Recipe):
    kind: Literal["kpis"] = "kpis"
    keys: list[str] = Field(min_length=1, max_length=8)


class ChartRecipe(_Recipe):
    """Gráfico o tabla: uno de la galería o una definición propia."""

    kind: Literal["chart"] = "chart"
    chart: str | None = Field(default=None, max_length=40)
    spec: ChartSpec | None = None
    width: Width = "full"

    @model_validator(mode="after")
    def _one_source(self) -> ChartRecipe:
        if (self.chart is None) == (self.spec is None):
            raise ValueError("Indica un gráfico de la galería o una definición propia.")
        return self


class HealthRecipe(_Recipe):
    kind: Literal["health"] = "health"


Recipe = Annotated[
    TopicRecipe | KpisRecipe | ChartRecipe | HealthRecipe, Field(discriminator="kind")
]


# ── Bloques ─────────────────────────────────────────────────────────────────
class _Block(BaseModel):
    id: str = Field(default_factory=new_id)


class HeadingBlock(_Block):
    type: Literal["heading"] = "heading"
    text: Title


class TextBlock(_Block):
    """Texto escrito por una persona. No lleva evidencia y se nota que es suyo."""

    type: Literal["text"] = "text"
    text: Body


class _DataBlock(_Block):
    # Un bloque añadido más tarde lleva datos más recientes que el resto: se dice.
    as_of: dt.date


class ReportStatement(Statement):
    # Retocada a mano: lo que dice lo sostiene quien la firma, no la aplicación.
    edited: bool = False


class StatementsBlock(_DataBlock):
    type: Literal["statements"] = "statements"
    recipe: TopicRecipe
    # El primer elemento es el párrafo principal; los demás, una lista.
    items: list[ReportStatement]
    evidence: list[CitationOut] = Field(default_factory=list)
    # «local» o el modelo que lo redactó.
    engine: str = "local"


class KpiTile(BaseModel):
    key: str
    name: str
    description: str
    unit: str
    direction: str
    target: float | None
    claim: ClaimType
    value: float | None
    status: HealthStatus | None
    previous: float | None
    delta: float | None
    is_improving: bool | None
    trend: list[TrendPoint]

    @classmethod
    def of(cls, result: KpiValue) -> KpiTile:
        kpi = result.kpi
        return cls(
            key=kpi.key,
            name=kpi.name,
            description=kpi.description,
            unit=kpi.unit,
            direction=kpi.direction,
            target=kpi.target,
            claim=kpi.claim,
            value=result.value,
            status=result.status,
            previous=result.previous,
            delta=result.delta,
            is_improving=result.is_improving,
            trend=[TrendPoint(label=label, value=value) for label, value in result.series],
        )


class KpisBlock(_DataBlock):
    type: Literal["kpis"] = "kpis"
    recipe: KpisRecipe
    items: list[KpiTile]
    currency: str


class ChartBlock(_DataBlock):
    type: Literal["chart"] = "chart"
    recipe: ChartRecipe
    # Título puesto a mano. Se conserva al recalcular los datos.
    title: Title | None = None
    data: ChartData
    # Lo que se ve en el gráfico, en una frase. Es también su texto alternativo.
    caption: str
    width: Width = "full"


class HealthCell(BaseModel):
    dimension: HealthDimension
    status: HealthStatus
    reason: str | None = None


class HealthRow(BaseModel):
    project_id: uuid.UUID
    code: str
    name: str
    overall: HealthStatus
    dimensions: list[HealthCell]


class HealthBlock(_DataBlock):
    type: Literal["health"] = "health"
    recipe: HealthRecipe
    rules_version: str
    rows: list[HealthRow]


DataBlock = StatementsBlock | KpisBlock | ChartBlock | HealthBlock
Block = Annotated[
    HeadingBlock | TextBlock | StatementsBlock | KpisBlock | ChartBlock | HealthBlock,
    Field(discriminator="type"),
]
