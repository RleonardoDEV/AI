"""Cálculo de un gráfico: valida la definición, agrupa y agrega."""

from __future__ import annotations

import datetime as dt
import difflib
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean
from typing import Any

from app import formatting as fmt
from app.charts.fields import DatasetDef, FieldDef, datasets
from app.charts.result import (
    Axis,
    Category,
    Cell,
    ChartData,
    Column,
    Point,
    Reference,
    Series,
    Stat,
    TrendPoint,
)
from app.charts.rows import CURRENCY, METRICS, ChartSource, Row, build_rows
from app.charts.spec import (
    Aggregation,
    ChartError,
    ChartSpec,
    ChartType,
    Dimension,
    Filter,
    FilterOp,
    Grain,
    Measure,
    Sort,
)
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.kpi.formula import evaluate
from app.intelligence.kpi.history import comparable_weeks
from app.intelligence.kpi.metrics import aggregate_metrics
from app.schemas.domain import ClaimType

MAX_SERIES = 8
# Unidades que no se suman: solo tiene sentido su media.
_RATES = ("pct", "chance", "ratio")
# Lo previsto, lo hecho y lo gastado llevan el mismo color en todos los gráficos.
_OWN_SLOT = {"planned_amount": 0, "bac": 0, "pv": 0, "ev": 1, "actual_amount": 2, "ac": 2}
# Filas de un mapa de calor.
_MAX_ROWS = 24
_MAX_BUCKETS = 60
_OTHERS = "Otros"
_DEFAULT_LIMIT = {
    ChartType.BAR: 12,
    ChartType.HBAR: 12,
    ChartType.SHARE: 6,
    ChartType.HEATMAP: 16,
    ChartType.SCATTER: 60,
    ChartType.TABLE: 50,
    ChartType.LIST: 10,
}
_AGG_SUFFIX = {
    Aggregation.MEAN: " (media)",
    Aggregation.MIN: " (mínimo)",
    Aggregation.MAX: " (máximo)",
}
_ADDITIVE = (Aggregation.COUNT, Aggregation.SUM)
_GRAIN_NAME = {Grain.WEEK: "semana", Grain.MONTH: "mes", Grain.QUARTER: "trimestre"}
_OPS_BY_KIND = {
    "text": (FilterOp.IN, FilterOp.NOT_IN, FilterOp.EMPTY, FilterOp.NOT_EMPTY),
    "enum": (FilterOp.IN, FilterOp.NOT_IN, FilterOp.EMPTY, FilterOp.NOT_EMPTY),
    "flag": (FilterOp.IN,),
    "number": (FilterOp.GTE, FilterOp.LTE, FilterOp.EMPTY, FilterOp.NOT_EMPTY),
    "date": (
        FilterOp.GTE,
        FilterOp.LTE,
        FilterOp.LAST_DAYS,
        FilterOp.NEXT_DAYS,
        FilterOp.EMPTY,
        FilterOp.NOT_EMPTY,
    ),
}


@dataclass(frozen=True, slots=True)
class _Value:
    """Valor de una dimensión, listo para pintar."""

    key: str
    label: str
    order: float = 0
    tone: Any = None
    date: dt.date | None = None


@dataclass(frozen=True, slots=True)
class _Metric:
    """Medida resuelta contra el catálogo."""

    key: str
    label: str
    unit: str
    claim: ClaimType
    is_additive: bool
    compute: Callable[[Sequence[Row]], float | None]
    kpi: Kpi | None = None


def _suggest(name: str, known: Iterable[str]) -> str:
    near = difflib.get_close_matches(name, list(known), n=1, cutoff=0.6)
    return f" ¿Querías decir «{near[0]}»?" if near else ""


# ── Resolución ──────────────────────────────────────────────────────────────
def find_dataset(key: str) -> DatasetDef:
    found = datasets().get(key)
    if found is None:
        raise ChartError(f"No existe el conjunto de datos «{key}».{_suggest(key, datasets())}")
    return found


def _find_field(dataset: DatasetDef, key: str) -> FieldDef:
    found = dataset.fields.get(key)
    if found is None:
        raise ChartError(
            f"«{dataset.label}» no tiene el campo «{key}».{_suggest(key, dataset.fields)}"
        )
    return found


def _dimension(dataset: DatasetDef, dimension: Dimension) -> FieldDef:
    found = _find_field(dataset, dimension.field)
    if found.kind == "number":
        raise ChartError(f"«{found.label}» es una cifra: úsala como medida, no como eje.")
    return found


def _numbers(rows: Sequence[Row], key: str) -> list[float]:
    return [float(v) for r in rows if (v := r.get(key)) is not None]


def _aggregator(key: str, agg: Aggregation) -> Callable[[Sequence[Row]], float | None]:
    def compute(rows: Sequence[Row]) -> float | None:
        values = _numbers(rows, key)
        if not values:
            # Sin filas, la suma es cero. Con filas pero sin cifras, no se sabe:
            # el gasto del mes que viene no es de 0 €.
            return 0.0 if agg is Aggregation.SUM and not rows else None
        if agg is Aggregation.SUM:
            return sum(values)
        if agg is Aggregation.MEAN:
            return fmean(values)
        return min(values) if agg is Aggregation.MIN else max(values)

    return compute


def _combined(rows: Sequence[Row]) -> Mapping[str, float | None]:
    return aggregate_metrics([r[METRICS] for r in rows])


def _measure(dataset: DatasetDef, measure: Measure, kpis: Mapping[str, Kpi]) -> _Metric:
    if measure.kpi is not None:
        if not dataset.has_metrics:
            raise ChartError("Los KPIs se representan sobre «Proyectos» o «Evolución semanal».")
        kpi = kpis.get(measure.kpi)
        if kpi is None:
            raise ChartError(f"No existe el KPI «{measure.kpi}».{_suggest(measure.kpi, kpis)}")
        return _Metric(
            key=kpi.key,
            label=measure.label or kpi.name,
            unit=kpi.unit,
            claim=kpi.claim,
            is_additive=False,
            # Un cociente no se promedia: se recalcula sobre las métricas sumadas.
            compute=lambda rows: evaluate(kpi.formula, _combined(rows)) if rows else None,
            kpi=kpi,
        )
    if measure.field is None or measure.agg is Aggregation.COUNT:
        noun = dataset.noun[:1].upper() + dataset.noun[1:]
        return _Metric(
            "count", measure.label or noun, "count", ClaimType.FACT, True, lambda rows: len(rows)
        )
    field = _find_field(dataset, measure.field)
    if measure.agg is Aggregation.DISTINCT:
        return _Metric(
            key=f"{field.key}.distinct",
            label=measure.label or f"{field.label} (distintos)",
            unit="count",
            claim=ClaimType.FACT,
            is_additive=False,
            compute=lambda rows: len({v for r in rows if (v := r.get(field.key)) is not None}),
        )
    if field.kind != "number":
        raise ChartError(f"«{field.label}» no es una cifra: solo se puede contar.")
    if field.is_metric and measure.agg is None:
        return _Metric(
            key=field.key,
            label=measure.label or field.label,
            unit=field.unit,
            claim=field.claim,
            is_additive=False,
            compute=lambda rows: _combined(rows)[field.key] if rows else None,
        )
    # Sumar porcentajes no significa nada: por defecto, su media.
    default = Aggregation.MEAN if field.unit in _RATES else Aggregation.SUM
    agg = measure.agg or default
    if agg is Aggregation.SUM and field.unit in _RATES:
        raise ChartError(f"«{field.label}» es un porcentaje: usa la media, no la suma.")
    return _Metric(
        key=f"{field.key}.{agg}",
        label=measure.label or f"{field.label}{_AGG_SUFFIX.get(agg, '')}",
        unit=field.unit,
        claim=field.claim,
        is_additive=agg in _ADDITIVE,
        compute=_aggregator(field.key, agg),
    )


# ── Filtros ─────────────────────────────────────────────────────────────────
def _as_date(value: object, field: FieldDef) -> dt.date:
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise ChartError(f"La fecha de «{field.label}» debe escribirse como 2026-12-31.") from exc


def _as_number(value: object, field: FieldDef) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ChartError(f"El filtro de «{field.label}» necesita un número.") from exc


def _predicate(field: FieldDef, item: Filter, today: dt.date) -> Callable[[Any], bool]:
    if item.op not in _OPS_BY_KIND[field.kind]:
        raise ChartError(f"El filtro «{item.op}» no se puede aplicar a «{field.label}».")
    if item.op is FilterOp.EMPTY:
        return lambda v: v is None
    if item.op is FilterOp.NOT_EMPTY:
        return lambda v: v is not None
    if not item.values:
        raise ChartError(f"El filtro de «{field.label}» no tiene ningún valor.")
    first = item.values[0]
    if item.op in (FilterOp.IN, FilterOp.NOT_IN):
        wanted = {_key_of(v) for v in item.values}
        if field.options and (unknown := wanted - field.options.keys()):
            options = ", ".join(field.options)
            raise ChartError(
                f"«{sorted(unknown)[0]}» no es un valor de «{field.label}». Hay: {options}."
            )
        if item.op is FilterOp.IN:
            return lambda v: _key_of(v) in wanted
        return lambda v: _key_of(v) not in wanted
    if item.op in (FilterOp.LAST_DAYS, FilterOp.NEXT_DAYS):
        span = dt.timedelta(days=min(_as_number(first, field), 3650))
        past = item.op is FilterOp.LAST_DAYS
        low, high = (today - span, today) if past else (today, today + span)
        return lambda v: v is not None and low <= v <= high
    limit: Any = _as_date(first, field) if field.kind == "date" else _as_number(first, field)
    if item.op is FilterOp.GTE:
        return lambda v: v is not None and v >= limit
    return lambda v: v is not None and v <= limit


def _key_of(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _filter_text(field: FieldDef, item: Filter) -> str:
    first = item.values[0] if item.values else ""
    match item.op:
        case FilterOp.EMPTY:
            return f"{field.label}: sin dato"
        case FilterOp.NOT_EMPTY:
            return f"{field.label}: con dato"
        case FilterOp.LAST_DAYS:
            return f"{field.label}: últimos {float(first):g} días"
        case FilterOp.NEXT_DAYS:
            return f"{field.label}: próximos {float(first):g} días"
        case FilterOp.GTE | FilterOp.LTE:
            sign = "desde" if item.op is FilterOp.GTE else "hasta"
            shown = (
                fmt.short_date(_as_date(first, field))
                if field.kind == "date"
                else fmt.quantity(_as_number(first, field), field.unit)
            )
            return f"{field.label}: {sign} {shown}"
        case _:
            if item.op is FilterOp.IN and len(item.values) == 1:
                option = field.options.get(_key_of(first))
                if option is not None and option.phrase:
                    return option.phrase
            names = [
                field.options[k].label if (k := _key_of(v)) in field.options else k or field.empty
                for v in item.values
            ]
            text = ", ".join(names[:3]) + (f" y {len(names) - 3} más" if len(names) > 3 else "")
            return f"{field.label}: {'todo menos ' if item.op is FilterOp.NOT_IN else ''}{text}"


# ── Ejes ────────────────────────────────────────────────────────────────────
def _bucket(day: dt.date, grain: Grain) -> dt.date:
    if grain is Grain.WEEK:
        return day - dt.timedelta(days=day.weekday())
    month = day.month if grain is Grain.MONTH else 3 * ((day.month - 1) // 3) + 1
    return day.replace(month=month, day=1)


def _following(day: dt.date, grain: Grain) -> dt.date:
    if grain is Grain.WEEK:
        return day + dt.timedelta(days=7)
    return _bucket(day + dt.timedelta(days=32 if grain is Grain.MONTH else 93), grain)


def _bucket_label(day: dt.date, grain: Grain) -> str:
    if grain is Grain.WEEK:
        return fmt.day_month(day)
    if grain is Grain.MONTH:
        return fmt.month_year(day)
    return f"T{(day.month + 2) // 3} {day.year}"


def _auto_grain(field: FieldDef, rows: Sequence[Row]) -> Grain:
    days = [d for r in rows if (d := r.get(field.key)) is not None]
    if field.key == "period":
        return Grain.MONTH
    span = (max(days) - min(days)).days if days else 0
    if span <= 200:
        return Grain.WEEK
    return Grain.MONTH if span <= 1100 else Grain.QUARTER


def _value(field: FieldDef, raw: object, grain: Grain | None) -> _Value | None:
    """Categoría de una fila. Una fecha vacía no tiene sitio en el eje: None."""
    if field.kind == "date":
        if not isinstance(raw, dt.date) or grain is None:
            return None
        start = _bucket(raw, grain)
        return _Value(start.isoformat(), _bucket_label(start, grain), start.toordinal(), date=start)
    key = _key_of(raw)
    if key in field.options:
        option = field.options[key]
        return _Value(key, option.label, list(field.options).index(key), option.tone)
    if not key:
        return _Value("", field.empty, 1e9, "muted")
    return _Value(key, key)


def _scale(field: FieldDef) -> list[_Value]:
    """Todos los valores de una escala, también los que no aparecen en los datos."""
    values = [_value(field, key, None) for key in field.options]
    return [v for v in values if v is not None]


@dataclass
class _Grouping:
    field: FieldDef
    grain: Grain | None
    values: dict[str, _Value]
    rows: dict[str, list[Row]]
    # Filas sin fecha: no caben en un eje temporal y hay que decirlo.
    skipped: int = 0

    @property
    def is_time(self) -> bool:
        return self.field.kind == "date"

    @property
    def axis(self) -> Axis:
        kind = "time" if self.is_time else "category"
        return Axis(label=self.field.label, kind=kind, grain=self.grain)


def _group(field: FieldDef, grain: Grain | None, rows: Sequence[Row]) -> _Grouping:
    if field.kind == "date" and grain is None:
        grain = _auto_grain(field, rows)
    result = _Grouping(field, grain if field.kind == "date" else None, {}, defaultdict(list))
    for row in rows:
        value = _value(field, row.get(field.key), result.grain)
        if value is None:
            result.skipped += 1
            continue
        result.values.setdefault(value.key, value)
        result.rows[value.key].append(row)
    return result


def _projects_in(rows: Iterable[Row]) -> set[str]:
    return {r["project"] for r in rows}


def _fill_time(grouping: _Grouping) -> list[_Value]:
    """Tramos consecutivos: una semana sin datos se ve como hueco, no se omite."""
    if not grouping.values or grouping.grain is None:
        return []
    days = sorted(v.date for v in grouping.values.values() if v.date is not None)
    result = []
    cursor = days[0]
    while cursor <= days[-1]:
        value = _value(grouping.field, cursor, grouping.grain)
        assert value is not None
        result.append(value)
        cursor = _following(cursor, grouping.grain)
    return result[-_MAX_BUCKETS:]


def _measure_slots(metrics: Sequence[_Metric]) -> list[int]:
    """El color de cada medida. Las que no tienen uno propio usan los que quedan libres."""
    if len(metrics) == 1:
        return [0]
    own = [_OWN_SLOT.get(m.key.partition(".")[0]) for m in metrics]
    kept = [None if slot in own[:i] else slot for i, slot in enumerate(own)]
    free = iter([i for i in range(2 * len(metrics)) if i not in kept])
    return [next(free) if slot is None else slot for slot in kept]


def _slots(domain: Sequence[str], shown: Collection[str]) -> dict[str, int]:
    """Color por entidad, en orden estable: filtrar no repinta a las que quedan."""
    if len(domain) > MAX_SERIES:
        domain = [key for key in domain if key in shown]
    return {key: i for i, key in enumerate(domain) if i < MAX_SERIES}


# ── Cálculo ─────────────────────────────────────────────────────────────────
class _Runner:
    def __init__(self, spec: ChartSpec, source: ChartSource) -> None:
        self.spec = spec
        self.source = source
        self.notes: list[str] = []
        # La tendencia de una métrica está en el histórico, aunque se pida "hoy".
        wants_trend = spec.type is ChartType.STAT and spec.dataset == "projects"
        self.dataset = find_dataset("history" if wants_trend else spec.dataset)
        # Sin medidas, lo natural es contar registros.
        measures = spec.measures or ([] if spec.type is ChartType.LIST else [Measure()])
        self.metrics = [_measure(self.dataset, m, source.kpis) for m in measures]
        self.scope = self._visible(build_rows(self.dataset.key, source))
        self.rows = self._filtered(self.scope)
        self._check_currency()

    # Preparación ------------------------------------------------------------
    def _visible(self, rows: list[Row]) -> list[Row]:
        asked = {f.field for f in self.spec.filters}
        asked |= {d.field for d in (self.spec.x, self.spec.series) if d is not None}
        for key, values in self.dataset.hidden.items():
            if key not in asked:
                rows = [r for r in rows if r.get(key) not in values]
                if self.dataset.hidden_note:
                    self.hidden_note = self.dataset.hidden_note
        return rows

    hidden_note: str | None = None

    def _filtered(self, rows: list[Row]) -> list[Row]:
        for item in self.spec.filters:
            field = _find_field(self.dataset, item.field)
            matches = _predicate(field, item, self.source.today)
            rows = [r for r in rows if matches(r.get(field.key))]
        return rows

    def _check_currency(self) -> None:
        self.currency = next(iter(sorted(self.source.currencies)), "EUR")
        used = {str(r[CURRENCY]) for r in self.rows}
        if len(used) == 1:
            self.currency = next(iter(used))
        elif len(used) > 1 and any(m.unit == "currency" for m in self.metrics):
            raise ChartError(
                "Los proyectos usan monedas distintas y sus importes no se pueden sumar. "
                "Filtra por proyecto."
            )

    def _latest(self, rows: Sequence[Row]) -> Sequence[Row]:
        """En el histórico, cada proyecto cuenta una vez: con su última foto."""
        if self.dataset.key != "history":
            return rows
        last: dict[str, Row] = {}
        for row in rows:
            current = last.get(row["project"])
            if current is None or row["date"] >= current["date"]:
                last[row["project"]] = row
        return list(last.values())

    def _compute(self, metric: _Metric, rows: Sequence[Row]) -> float | None:
        value = metric.compute(self._latest(rows))
        return round(value, 4) if value is not None else None

    # Validación -------------------------------------------------------------
    def _need(self, condition: bool, message: str) -> None:
        if not condition:
            raise ChartError(message)

    def _one_unit(self) -> _Metric:
        units = {m.unit for m in self.metrics}
        self._need(
            len(units) == 1,
            "Las medidas tienen unidades distintas. Haz un gráfico para cada una: "
            "dos escalas en el mismo eje inducen a error.",
        )
        return self.metrics[0]

    # Dimensiones ------------------------------------------------------------
    def _x(self, rows: Sequence[Row]) -> _Grouping:
        assert self.spec.x is not None
        grouping = _group(_dimension(self.dataset, self.spec.x), self.spec.x.grain, rows)
        if grouping.skipped:
            self.notes.append(
                f"{grouping.skipped} de {len(rows)} {self.dataset.noun} no tienen "
                f"«{fmt.lower_first(grouping.field.label)}»."
            )
        return grouping

    def _slots(self, grouping: _Grouping, shown: Sequence[_Value]) -> dict[str, int]:
        keys = {v.key for v in shown}
        if grouping.field.key == "project":
            # El mismo proyecto lleva el mismo color en todos los gráficos.
            return _slots(sorted(self.source.names.values(), key=str.casefold), keys)
        domain = _group(grouping.field, grouping.grain, self.scope).values.values()
        ordered = sorted(domain, key=lambda v: (v.order, v.label.casefold()))
        return _slots([v.key for v in ordered], keys)

    def _is_split_by_project(self) -> bool:
        used = {d.field for d in (self.spec.x, self.spec.series) if d is not None}
        return "project" in used

    def _ordered(self, grouping: _Grouping, metric: _Metric) -> list[_Value]:
        if grouping.is_time:
            values = _fill_time(grouping)
            if self.dataset.key == "history" and not self._is_split_by_project():
                return self._comparable(grouping, values)
            return values
        values = list(grouping.values.values())
        if self.spec.type is ChartType.HEATMAP and grouping.field.is_level:
            # Se lee como una matriz de riesgos: de menos a más, hacia la derecha.
            return _scale(grouping.field)[::-1]
        sort = self.spec.sort
        if sort is Sort.AUTO:
            sort = Sort.VALUE_DESC if grouping.field.kind == "text" else Sort.AUTO
        if sort is Sort.AUTO:
            return sorted(values, key=lambda v: v.order)
        if sort is Sort.LABEL:
            return sorted(values, key=lambda v: v.label.casefold())
        totals = {v.key: self._compute(metric, grouping.rows[v.key]) for v in values}
        sign = -1 if sort is Sort.VALUE_DESC else 1

        def rank(value: _Value) -> tuple[bool, float, str]:
            total = totals[value.key]
            return (total is None, sign * (total or 0), value.label.casefold())

        return sorted(values, key=rank)

    def _comparable(self, grouping: _Grouping, values: Sequence[_Value]) -> list[_Value]:
        counts = [len(_projects_in(grouping.rows.get(v.key, ()))) for v in values]
        whole = comparable_weeks(counts)
        kept = [(v, n) for v, n, is_whole in zip(values, counts, whole, strict=True) if is_whole]
        if kept and kept[0][1] != kept[-1][1] and self.spec.type is not ChartType.STAT:
            first, last = kept[0][1], kept[-1][1]
            self.notes.append(
                f"No siempre son los mismos proyectos: {first} al principio y {last} al final."
            )
        return [value for value, _ in kept]

    def _limit(self) -> int:
        limit = self.spec.limit or _DEFAULT_LIMIT.get(self.spec.type, _MAX_BUCKETS)
        return min(limit, 200 if self.spec.type in (ChartType.TABLE, ChartType.LIST) else 60)

    def _cut(self, values: list[_Value], what: str) -> list[_Value]:
        limit = self._limit()
        if len(values) <= limit:
            return values
        self.notes.append(f"Se muestran {limit} de {len(values)} ({fmt.lower_first(what)}).")
        return values[:limit]

    # Resultado --------------------------------------------------------------
    def _axis_for(self, metric: _Metric) -> Axis:
        label = metric.label if len(self.metrics) == 1 else ""
        return Axis(label=label, kind="number", unit=metric.unit)

    def _claim(self) -> ClaimType:
        order = (ClaimType.PREDICTION, ClaimType.INFERENCE)
        used = [m.claim for m in self.metrics]
        for dimension in (self.spec.x, self.spec.series):
            if dimension is not None:
                used.append(_find_field(self.dataset, dimension.field).claim)
        used.extend(_find_field(self.dataset, c).claim for c in self.spec.columns)
        return next((c for c in order if c in used), ClaimType.FACT)

    def _source_line(self) -> str:
        projects = len(self.source.slices)
        scope = self.source.slices[0].project.name if projects == 1 else f"{projects} proyectos"
        parts = [self.dataset.source, scope]
        if self.hidden_note:
            parts.append(self.hidden_note)
        return " · ".join(parts)

    def _finish(self, **fields: Any) -> ChartData:
        subtitle = " · ".join(
            _filter_text(_find_field(self.dataset, f.field), f) for f in self.spec.filters
        )
        return ChartData(
            type=self.spec.type,
            title=self.spec.title or self.title(),
            subtitle=subtitle or None,
            currency=self.currency,
            is_level=self.dataset.key == "history" or not all(m.is_additive for m in self.metrics),
            row_count=len(self.rows),
            claim=self._claim(),
            source=self._source_line(),
            notes=self.notes,
            as_of=self.source.today,
            **fields,
        )

    def _references(self, metric: _Metric, axis: str = "y") -> list[Reference]:
        target = self.spec.target if axis == "y" else None
        if target is None and metric.kpi is not None and len(self.metrics) <= 2:
            target = metric.kpi.target
        if target is None:
            return []
        shown = fmt.quantity(target, metric.unit, self.currency)
        return [Reference(value=target, label=f"Objetivo {shown}", axis=axis)]

    def title(self) -> str:
        spec, metrics = self.spec, self.metrics
        if spec.type is ChartType.LIST or not metrics:
            return self.dataset.label
        subject = metrics[0].label
        if spec.type is ChartType.SCATTER and len(metrics) == 2:
            subject = f"{subject} frente a {fmt.lower_first(metrics[1].label)}"
        elif len(metrics) > 1:
            subject = fmt.join([subject, *(fmt.lower_first(m.label) for m in metrics[1:])])
        parts = []
        for dimension in (spec.x, spec.series):
            if dimension is None:
                continue
            field = _find_field(self.dataset, dimension.field)
            if field.kind == "date":
                grain = dimension.grain or _auto_grain(field, self.rows)
                parts.append(_GRAIN_NAME[grain])
            else:
                parts.append(fmt.lower_first(field.label))
        return f"{subject} por {' y '.join(parts)}" if parts else subject

    # Tipos ------------------------------------------------------------------
    def run(self) -> ChartData:
        match self.spec.type:
            case ChartType.STAT:
                return self._stat()
            case ChartType.LIST:
                return self._list()
            case ChartType.TABLE:
                return self._table()
            case ChartType.SCATTER:
                return self._scatter()
            case _:
                return self._matrix()

    def _matrix(self) -> ChartData:
        """Barras, líneas, áreas, partes de un todo y mapas de calor."""
        spec = self.spec
        self._need(spec.x is not None, "Falta elegir por qué se agrupa.")
        metric = self._one_unit()
        self._need(
            spec.series is None or len(self.metrics) == 1,
            "Elige varias medidas o un desglose, pero no ambos.",
        )
        if spec.type is ChartType.HEATMAP:
            self._need(spec.series is not None, "Un mapa de calor necesita filas y columnas.")
        if spec.type is ChartType.SHARE:
            self._need(
                spec.series is None and len(self.metrics) == 1,
                "Las partes de un todo se calculan con una sola medida y sin desglose.",
            )
            self._need(metric.is_additive, "Solo un recuento o una suma se reparte en partes.")
        x = self._x(self.rows)
        if spec.type in (ChartType.LINE, ChartType.AREA):
            self._need(x.is_time, "Una línea necesita fechas en el eje. Usa barras.")
        if spec.cumulative:
            self._need(x.is_time and metric.is_additive, "Solo se acumulan recuentos y sumas.")
        values = self._ordered(x, metric)
        if spec.type is ChartType.SHARE:
            return self._share(x, values, metric)
        if not x.is_time:
            values = self._cut(values, x.field.label)

        series = (
            self._series_by_dimension(x, values, metric)
            if spec.series is not None
            else [
                Series(
                    key=m.key,
                    label=m.label,
                    slot=slot,
                    values=self._row_values(m, [x.rows.get(v.key, []) for v in values]),
                )
                for m, slot in zip(self.metrics, _measure_slots(self.metrics), strict=True)
            ]
        )
        single = len(series) == 1 and spec.series is None
        group = None
        if spec.series is not None:
            field = _find_field(self.dataset, spec.series.field)
            group = Axis(label=field.label, kind="category")
        return self._finish(
            x=x.axis,
            y=self._axis_for(metric),
            group=group,
            categories=[
                Category(key=v.key, label=v.label, tone=v.tone if single else None, date=v.date)
                for v in values
            ],
            series=series,
            stacked=spec.stacked and spec.series is not None and metric.is_additive,
            references=self._references(metric) if spec.type is not ChartType.HEATMAP else [],
        )

    def _row_values(self, metric: _Metric, groups: Sequence[Sequence[Row]]) -> list[float | None]:
        values = [self._compute(metric, rows) for rows in groups]
        if not self.spec.cumulative:
            return values
        total, running = 0.0, []
        for value in values:
            total += value or 0
            running.append(round(total, 4))
        return list(running)

    def _series_by_dimension(
        self, x: _Grouping, values: Sequence[_Value], metric: _Metric
    ) -> list[Series]:
        assert self.spec.series is not None
        field = _dimension(self.dataset, self.spec.series)
        kept = [row for v in values for row in x.rows.get(v.key, [])]
        split = _group(field, self.spec.series.grain, kept)
        shown = sorted(split.values.values(), key=lambda v: (v.order, v.label.casefold()))
        if self.spec.type is ChartType.HEATMAP and field.is_level:
            shown = _scale(field)
        folded: list[_Value] = []
        cap = _MAX_ROWS if self.spec.type is ChartType.HEATMAP else MAX_SERIES
        if len(shown) > cap:
            totals = {v.key: self._compute(metric, split.rows.get(v.key, [])) or 0 for v in shown}
            ranked = sorted(shown, key=lambda v: -abs(totals[v.key]))
            can_fold = metric.is_additive and self.spec.type is not ChartType.HEATMAP
            keep = {v.key for v in ranked[: cap - 1 if can_fold else cap]}
            folded = [v for v in shown if v.key not in keep] if can_fold else []
            if not can_fold:
                self.notes.append(
                    f"Se muestran {cap} de {len(shown)} ({fmt.lower_first(field.label)})."
                )
            shown = [v for v in shown if v.key in keep]
        slots = self._slots(split, shown)
        members = {v.key: {id(r) for r in split.rows[v.key]} for v in split.values.values()}

        def _cells(keys: Collection[str]) -> list[float | None]:
            ids = set().union(*(members.get(k, set()) for k in keys))
            groups = [[r for r in x.rows.get(v.key, []) if id(r) in ids] for v in values]
            cells = self._row_values(metric, groups)
            if metric.is_additive:
                return cells
            return [c if g else None for c, g in zip(cells, groups, strict=True)]

        result = [
            Series(
                key=v.key,
                label=v.label,
                tone=v.tone,
                slot=None if v.tone else slots.get(v.key),
                values=_cells([v.key]),
            )
            for v in shown
        ]
        if folded:
            result.append(
                Series(
                    key="otros",
                    label=f"{_OTHERS} ({len(folded)})",
                    tone="muted",
                    values=_cells([v.key for v in folded]),
                )
            )
        return result

    def _share(self, x: _Grouping, values: list[_Value], metric: _Metric) -> ChartData:
        limit = self._limit()
        totals = {v.key: self._compute(metric, x.rows[v.key]) or 0 for v in values}
        values = [v for v in values if totals[v.key] > 0]
        folded: list[_Value] = []
        if len(values) > limit:
            ranked = sorted(values, key=lambda v: -totals[v.key])
            keep = {v.key for v in ranked[: limit - 1]}
            folded = [v for v in values if v.key not in keep]
            values = [v for v in values if v.key in keep]
        slots = self._slots(x, values)
        categories = [
            Category(
                key=v.key,
                label=v.label,
                tone=v.tone,
                slot=None if v.tone else slots.get(v.key),
                date=v.date,
            )
            for v in values
        ]
        amounts: list[float | None] = [totals[v.key] for v in values]
        if folded:
            categories.append(
                Category(key="otros", label=f"{_OTHERS} ({len(folded)})", tone="muted")
            )
            amounts.append(round(sum(totals[v.key] for v in folded), 4))
        return self._finish(
            x=x.axis,
            y=self._axis_for(metric),
            categories=categories,
            series=[Series(key=metric.key, label=metric.label, slot=0, values=amounts)],
        )

    def _scatter(self) -> ChartData:
        self._need(self.spec.x is not None, "Falta elegir qué representa cada punto.")
        self._need(len(self.metrics) == 2, "Una dispersión necesita dos medidas.")
        grouping = self._x(self.rows)
        self._need(not grouping.is_time, "Cada punto debe ser algo con nombre, no una fecha.")
        first, second = self.metrics
        points, missing = [], []
        for value in sorted(grouping.values.values(), key=lambda v: v.label.casefold()):
            rows = grouping.rows[value.key]
            a, b = self._compute(first, rows), self._compute(second, rows)
            if a is None or b is None:
                missing.append(value.label)
                continue
            points.append(Point(key=value.key, label=value.label, x=a, y=b))
        if missing:
            shown = ", ".join(missing[:3]) + (" y otros" if len(missing) > 3 else "")
            self.notes.append(f"Sin datos suficientes para situar: {shown}.")
        return self._finish(
            x=Axis(label=first.label, kind="number", unit=first.unit),
            y=Axis(label=second.label, kind="number", unit=second.unit),
            group=grouping.axis,
            points=points[: self._limit()],
            references=[*self._references(first, "x"), *self._references(second)],
        )

    def _stat(self) -> ChartData:
        self._need(len(self.metrics) == 1, "Una cifra destacada muestra una sola medida.")
        self._need(
            self.spec.x is None and self.spec.series is None,
            "Una cifra destacada no lleva ejes ni desglose.",
        )
        metric = self.metrics[0]
        if self.dataset.key != "history":
            stat = Stat(value=self._compute(metric, self.rows))
            return self._finish(y=self._axis_for(metric), stat=stat)
        weeks = _group(self.dataset.fields["date"], Grain.WEEK, self.rows)
        values = self._ordered(weeks, metric)
        trend = [
            TrendPoint(label=v.label, value=self._compute(metric, weeks.rows[v.key]))
            for v in values
            if v.key in weeks.rows
        ]
        value = trend[-1].value if trend else None
        last = next((i for i in range(len(trend) - 2, -1, -1) if trend[i].value is not None), None)
        previous = trend[last].value if last is not None else None
        same = value
        if last is not None:
            # Solo los que ya estaban: crear un proyecto no es que los demás vayan a peor.
            before, today = (weeks.rows[v.key] for v in (values[last], values[-1]))
            known = _projects_in(before)
            same = self._compute(metric, [r for r in today if r["project"] in known])
        kpi = metric.kpi
        stat = Stat(
            value=value,
            previous=previous,
            delta=round(same - previous, 4) if same is not None and previous is not None else None,
            direction=kpi.direction if kpi else None,
            status=kpi.status(value) if kpi else None,
            trend=trend,
        )
        return self._finish(
            y=self._axis_for(metric), stat=stat, references=self._references(metric)
        )

    def _table(self) -> ChartData:
        self._need(self.spec.x is not None, "Falta elegir qué representa cada fila.")
        self._need(self.spec.series is None, "Una tabla no admite desglose. Usa un mapa de calor.")
        grouping = self._x(self.rows)
        values = self._ordered(grouping, self.metrics[0])
        if not grouping.is_time:
            values = self._cut(values, grouping.field.label)
        field = grouping.field
        first = Column(key=field.key, label=field.label, kind="text")
        return self._finish(
            x=grouping.axis,
            columns=[
                first,
                *(
                    Column(key=m.key, label=m.label, kind="number", unit=m.unit)
                    for m in self.metrics
                ),
            ],
            rows=[
                [
                    Cell(value=v.key, label=v.label, tone=v.tone),
                    *(
                        Cell(value=self._compute(m, grouping.rows.get(v.key, [])))
                        for m in self.metrics
                    ),
                ]
                for v in values
            ],
        )

    def _list(self) -> ChartData:
        keys = self.spec.columns or [self.dataset.title_field]
        if len(self.source.slices) == 1 and len(keys) > 2:
            # Con un solo proyecto, repetir su nombre en cada fila no dice nada.
            keys = [k for k in keys if k != "project"]
        fields = [_find_field(self.dataset, k) for k in keys]
        rows = list(self.rows)
        order = self.spec.order_by or self.dataset.default_date
        if order is not None:
            field = _find_field(self.dataset, order)
            ranks = {k: i for i, k in enumerate(field.options)}

            def rank(row: Row) -> Any:
                value = row[field.key]
                return ranks.get(_key_of(value), len(ranks)) if ranks else value

            known = [r for r in rows if r.get(order) is not None]
            known.sort(key=rank, reverse=self.spec.descending)
            rows = known + [r for r in rows if r.get(order) is None]
        limit = self._limit()
        if len(rows) > limit:
            self.notes.append(f"Se muestran {limit} de {len(rows)} {self.dataset.noun}.")
        mixed = len({r[CURRENCY] for r in rows}) > 1

        def cell(field: FieldDef, row: Row) -> Cell:
            raw = row.get(field.key)
            if raw is None:
                return Cell()
            if field.kind == "date":
                return Cell(value=raw.isoformat())
            if field.options:
                option = field.options.get(_key_of(raw))
                return Cell(
                    value=raw,
                    label=option.label if option else None,
                    tone=option.tone if option else None,
                )
            if field.unit == "currency" and mixed:
                return Cell(value=raw, label=fmt.money(float(raw), row[CURRENCY]))
            return Cell(value=raw)

        return self._finish(
            columns=[Column(key=f.key, label=f.label, kind=f.kind, unit=f.unit) for f in fields],
            rows=[[cell(f, row) for f in fields] for row in rows[:limit]],
        )


def run_chart(spec: ChartSpec, source: ChartSource) -> ChartData:
    """Calcula el gráfico. Lanza ChartError si la definición no tiene sentido."""
    return _Runner(spec, source).run()
