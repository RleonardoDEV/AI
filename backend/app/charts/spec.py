"""Definición de un gráfico."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Key = Annotated[str, StringConstraints(min_length=1, max_length=60)]
Text = Annotated[str, StringConstraints(max_length=120)]


class ChartType(StrEnum):
    BAR = "bar"
    HBAR = "hbar"
    LINE = "line"
    AREA = "area"
    # Partes de un todo en una sola barra segmentada.
    SHARE = "share"
    HEATMAP = "heatmap"
    SCATTER = "scatter"
    STAT = "stat"
    TABLE = "table"
    # Registros sueltos, sin agregar.
    LIST = "list"


class Aggregation(StrEnum):
    COUNT = "count"
    SUM = "sum"
    MEAN = "mean"
    MIN = "min"
    MAX = "max"
    DISTINCT = "distinct"


class Grain(StrEnum):
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"


class FilterOp(StrEnum):
    IN = "in"
    NOT_IN = "not_in"
    GTE = "gte"
    LTE = "lte"
    # Relativos a hoy: un panel guardado sigue siendo útil el mes que viene.
    LAST_DAYS = "last_days"
    NEXT_DAYS = "next_days"
    EMPTY = "empty"
    NOT_EMPTY = "not_empty"


class Sort(StrEnum):
    # Cronológico, orden natural de la escala o de mayor a menor, según el eje.
    AUTO = "auto"
    VALUE_DESC = "value_desc"
    VALUE_ASC = "value_asc"
    LABEL = "label"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Dimension(_Model):
    field: Key
    # Solo para fechas. Sin valor se elige según el tramo que cubran los datos.
    grain: Grain | None = None


class Measure(_Model):
    """Un recuento, un campo agregado o un KPI. Nunca varios a la vez."""

    field: Key | None = None
    agg: Aggregation | None = None
    kpi: Key | None = None
    label: Text | None = None


class Filter(_Model):
    field: Key
    op: FilterOp = FilterOp.IN
    values: list[str | float | bool] = Field(default_factory=list, max_length=60)


class ChartSpec(_Model):
    type: ChartType
    dataset: Key
    x: Dimension | None = None
    series: Dimension | None = None
    measures: list[Measure] = Field(default_factory=list, max_length=6)
    # Solo para `list`: campos que se muestran de cada registro.
    columns: list[Key] = Field(default_factory=list, max_length=8)
    filters: list[Filter] = Field(default_factory=list, max_length=8)
    sort: Sort = Sort.AUTO
    # Solo para `list`: campo por el que se ordena.
    order_by: Key | None = None
    descending: bool = False
    limit: int | None = Field(default=None, ge=1, le=200)
    stacked: bool = True
    cumulative: bool = False
    # Línea de referencia. Con un KPI, su objetivo se dibuja solo.
    target: float | None = None
    title: Text | None = None


class ChartError(ValueError):
    """La definición no se puede calcular. El mensaje se muestra tal cual."""
