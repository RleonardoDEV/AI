"""Gráficos: catálogo de datos, galería y cálculo."""

from __future__ import annotations

import uuid
from typing import Annotated

import anyio.to_thread
from fastapi import APIRouter
from pydantic import Field, StringConstraints

from app.api.v1.common import ApiModel, Input
from app.auth.deps import CurrentUser
from app.charts.engine import run_chart
from app.charts.fields import DatasetDef, datasets
from app.charts.library import chart_library
from app.charts.result import ChartData
from app.charts.spec import Aggregation, ChartError, ChartSpec, ChartType, Grain
from app.context import Ctx, Db
from app.errors import InvalidError
from app.schemas.domain import ClaimType
from app.services.charts import chart_source
from app.services.kpis import workspace_kpis

router = APIRouter(prefix="/charts", tags=["gráficos"])

_TYPES = {
    ChartType.BAR: ("Columnas", "Comparar cantidades o ver su evolución por periodos."),
    ChartType.HBAR: ("Barras", "Comparar elementos con nombre, de mayor a menor."),
    ChartType.LINE: ("Líneas", "Ver cómo cambian una o varias series en el tiempo."),
    ChartType.AREA: ("Área", "Ver el volumen de una serie en el tiempo."),
    ChartType.SHARE: ("Reparto", "Ver cómo se divide un total en pocas partes."),
    ChartType.HEATMAP: ("Mapa de calor", "Cruzar dos categorías y ver dónde se concentra."),
    ChartType.SCATTER: ("Dispersión", "Situar elementos según dos medidas."),
    ChartType.STAT: ("Cifra", "Destacar un único número con su tendencia."),
    ChartType.TABLE: ("Tabla", "Comparar varias medidas con unidades distintas."),
    ChartType.LIST: ("Lista", "Ver los registros uno a uno."),
}
_AGGREGATIONS = {
    Aggregation.COUNT: "Número de registros",
    Aggregation.SUM: "Suma",
    Aggregation.MEAN: "Media",
    Aggregation.MIN: "Mínimo",
    Aggregation.MAX: "Máximo",
    Aggregation.DISTINCT: "Valores distintos",
}
_GRAINS = {Grain.WEEK: "Semana", Grain.MONTH: "Mes", Grain.QUARTER: "Trimestre"}


class OptionOut(ApiModel):
    key: str
    label: str
    tone: str | None = None


class FieldOut(ApiModel):
    key: str
    label: str
    kind: str
    unit: str
    options: list[OptionOut]
    claim: ClaimType
    is_metric: bool


class DatasetOut(ApiModel):
    key: str
    label: str
    noun: str
    description: str
    title_field: str
    default_date: str | None
    has_metrics: bool
    fields: list[FieldOut]

    @classmethod
    def of(cls, item: DatasetDef) -> DatasetOut:
        return cls(
            key=item.key,
            label=item.label,
            noun=item.noun,
            description=item.description,
            title_field=item.title_field,
            default_date=item.default_date,
            has_metrics=item.has_metrics,
            fields=[
                FieldOut(
                    key=f.key,
                    label=f.label,
                    kind=f.kind,
                    unit=f.unit,
                    options=[
                        OptionOut(key=k, label=o.label, tone=o.tone) for k, o in f.options.items()
                    ],
                    claim=f.claim,
                    is_metric=f.is_metric,
                )
                for f in item.fields.values()
            ],
        )


class ChoiceOut(ApiModel):
    key: str
    label: str
    description: str = ""


class KpiChoiceOut(ApiModel):
    key: str
    name: str
    category: str
    unit: str


class CatalogOut(ApiModel):
    datasets: list[DatasetOut]
    types: list[ChoiceOut]
    aggregations: list[ChoiceOut]
    grains: list[ChoiceOut]
    kpis: list[KpiChoiceOut]


class LibraryChartOut(ApiModel):
    key: str
    name: str
    category: str
    description: str
    spec: ChartSpec


class ChartQueryIn(Input):
    spec: ChartSpec
    # Vacío: todos los proyectos visibles.
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class BatchItemIn(Input):
    id: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    spec: ChartSpec


class ChartBatchIn(Input):
    items: list[BatchItemIn] = Field(min_length=1, max_length=40)
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class BatchItemOut(ApiModel):
    id: str
    chart: ChartData | None = None
    # Un widget mal definido enseña su error sin tumbar el resto del panel.
    error: str | None = None


@router.get("/catalog")
async def read_catalog(principal: CurrentUser, db: Db) -> CatalogOut:
    """Qué se puede representar: datos, campos, medidas y KPIs del espacio."""
    kpis = await workspace_kpis(db, principal.tenant.id)
    return CatalogOut(
        datasets=[DatasetOut.of(d) for d in datasets().values()],
        types=[ChoiceOut(key=k, label=v[0], description=v[1]) for k, v in _TYPES.items()],
        aggregations=[ChoiceOut(key=k, label=v) for k, v in _AGGREGATIONS.items()],
        grains=[ChoiceOut(key=k, label=v) for k, v in _GRAINS.items()],
        kpis=[
            KpiChoiceOut(key=k.key, name=k.name, category=k.category, unit=k.unit)
            for k in kpis.values()
        ],
    )


@router.get("/library")
async def read_library(_: CurrentUser) -> list[LibraryChartOut]:
    return [LibraryChartOut.model_validate(c) for c in chart_library().values()]


@router.post("/query")
async def query_chart(
    body: ChartQueryIn, principal: CurrentUser, context: Ctx, db: Db
) -> ChartData:
    source = await chart_source(context, db, principal, body.project_ids)
    try:
        return await anyio.to_thread.run_sync(run_chart, body.spec, source)
    except ChartError as exc:
        raise InvalidError(str(exc), code="chart") from exc


@router.post("/batch")
async def query_charts(
    body: ChartBatchIn, principal: CurrentUser, context: Ctx, db: Db
) -> list[BatchItemOut]:
    """Todos los gráficos de un panel en una petición y sobre la misma foto."""
    source = await chart_source(context, db, principal, body.project_ids)

    def _run() -> list[BatchItemOut]:
        results = []
        for item in body.items:
            try:
                results.append(BatchItemOut(id=item.id, chart=run_chart(item.spec, source)))
            except ChartError as exc:
                results.append(BatchItemOut(id=item.id, error=str(exc)))
        return results

    return await anyio.to_thread.run_sync(_run)
