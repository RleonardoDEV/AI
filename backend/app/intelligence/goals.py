"""Objetivos: cuánto se ha avanzado hacia cada resultado y si se llega a tiempo.

El avance no lo escribe nadie: sale del KPI que mide el resultado, desde donde estaba
hasta donde tiene que llegar, y se compara con la parte del plazo que ya ha pasado.
Solo se anota a mano lo que la aplicación no puede medir.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from app import formatting as fmt
from app.intelligence.grading import grade, plural
from app.intelligence.kpi.catalog import Direction, Kpi, kpi_value
from app.schemas.domain import ClaimType, HealthStatus

_RULES = Path(__file__).with_name("goals.yaml")
# Un objetivo sin acabar nunca se enseña como hecho por culpa del redondeo.
_ALMOST = 99.0

Metrics = Mapping[str, float | None]
History = Sequence[tuple[str, Metrics]]


class GoalState(StrEnum):
    UPCOMING = "upcoming"
    ACTIVE = "active"
    # Se acabó el plazo y nadie lo ha cerrado todavía.
    ENDED = "ended"
    CLOSED = "closed"


class Reading(BaseModel):
    """Valor que alguien anotó un día."""

    model_config = ConfigDict(frozen=True)

    on: dt.date
    value: float


class KeyResult(BaseModel):
    """Resultado clave: qué se mide, desde dónde y hasta dónde. Se guarda así."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    unit: str
    target: float
    # Sin KPI, el valor se anota a mano en `log`.
    kpi: str | None = None
    # Vacío hasta que empieza el plazo, o mientras el KPI no se pueda calcular.
    start: float | None = None
    log: tuple[Reading, ...] = ()
    # Lo que valía al acabar el plazo o al cerrarlo. Desde entonces ya no cambia.
    final: float | None = None


@dataclass(frozen=True, slots=True)
class Measured:
    """Un resultado con su valor y lo que significa a estas alturas del plazo."""

    result: KeyResult
    direction: Direction
    value: float | None
    # Ya se cumplía al empezar: se trata de no perderlo, y se exige desde el primer día.
    is_upkeep: bool
    is_met: bool
    # Porcentajes. Sin valor no hay avance que contar.
    progress: float | None
    expected: float
    status: HealthStatus
    claim: ClaimType
    # Valor de cada semana desde que empezó, de más antigua a más reciente.
    series: tuple[Reading, ...] = ()

    @property
    def gap(self) -> float:
        """Puntos que faltan frente a lo que tocaría."""
        return max(0.0, self.expected - self.progress) if self.progress is not None else 0.0


@dataclass(frozen=True, slots=True)
class Point:
    on: dt.date
    progress: float
    expected: float


@dataclass(frozen=True, slots=True)
class Standing:
    """Cómo va un objetivo. Está como el peor de sus resultados."""

    state: GoalState
    results: tuple[Measured, ...]
    progress: float | None
    expected: float
    status: HealthStatus
    points: tuple[Point, ...] = ()

    @property
    def unknown(self) -> int:
        return sum(r.progress is None for r in self.results)

    @property
    def holding_back(self) -> Measured | None:
        """El resultado que más retrasa, si alguno va por detrás."""
        late = [r for r in self.results if r.status.rank > HealthStatus.GREEN.rank]
        return max(late, key=lambda r: (r.status.rank, r.gap)) if late else None


@lru_cache(maxsize=1)
def goal_rules() -> dict[str, Any]:
    rules: dict[str, Any] = yaml.safe_load(_RULES.read_text(encoding="utf-8"))
    return rules


def state_of(starts_on: dt.date, ends_on: dt.date, today: dt.date, *, is_closed: bool) -> GoalState:
    if is_closed:
        return GoalState.CLOSED
    if today < starts_on:
        return GoalState.UPCOMING
    return GoalState.ENDED if today > ends_on else GoalState.ACTIVE


def elapsed_pct(starts_on: dt.date, ends_on: dt.date, day: dt.date) -> float:
    """Parte del plazo que ha pasado, contando el primer día y el último enteros."""
    total = (ends_on - starts_on).days + 1
    return min(100.0, max(0.0, 100 * ((day - starts_on).days + 1) / total))


def _reaches(value: float, target: float, direction: Direction) -> bool:
    return value >= target if direction == "up" else value <= target


def direction_of(result: KeyResult, kpi: Kpi | None) -> Direction:
    if kpi is not None:
        return kpi.direction
    return "down" if result.start is not None and result.target < result.start else "up"


def _closeness(value: float, target: float, direction: Direction) -> float:
    """Cuánto le falta a un valor para el que había que mantener."""
    part, whole = (value, target) if direction == "up" else (target, value)
    return min(_ALMOST, max(0.0, 100 * part / whole)) if whole > 0 else 0.0


def _worst(statuses: Sequence[HealthStatus]) -> HealthStatus:
    known = [s for s in statuses if s is not HealthStatus.UNKNOWN]
    return max(known, key=lambda s: s.rank) if known else HealthStatus.UNKNOWN


def measure(result: KeyResult, kpi: Kpi | None, value: float | None, elapsed: float) -> Measured:
    direction = direction_of(result, kpi)
    start, target = result.start, result.target
    is_upkeep = start is not None and _reaches(start, target, direction)
    expected = 100.0 if is_upkeep else elapsed
    claim = kpi.claim if kpi is not None else ClaimType.FACT
    known: dict[str, Any] = {
        "result": result,
        "direction": direction,
        "value": value,
        "is_upkeep": is_upkeep,
        "expected": expected,
        "claim": claim,
    }
    if value is None or start is None:
        return Measured(**known, is_met=False, progress=None, status=HealthStatus.UNKNOWN)
    if _reaches(value, target, direction):
        return Measured(**known, is_met=True, progress=100.0, status=HealthStatus.GREEN)
    behind = goal_rules()["behind"]
    if is_upkeep:
        progress = _closeness(value, target, direction)
        # Se usa el color que ese KPI ya tiene en el resto de la aplicación, si lo tiene.
        shown = (kpi.status(value) if kpi is not None else None) or grade(100 - progress, behind)
        status = _worst([HealthStatus.YELLOW, shown])
    else:
        progress = min(_ALMOST, max(0.0, 100 * (value - start) / (target - start)))
        status = grade(expected - progress, behind)
    return Measured(**known, is_met=False, progress=progress, status=status)


def _monday(iso_week: str) -> dt.date:
    year, week = iso_week.split("-W")
    return dt.date.fromisocalendar(int(year), int(week), 1)


def _logged(result: KeyResult, day: dt.date) -> float | None:
    """Lo último que se había anotado ese día. Antes de la primera nota, la salida."""
    past = [r for r in result.log if r.on <= day]
    return max(past, key=lambda r: r.on).value if past else result.start


def value_at_start(
    kpi: Kpi, metrics: Metrics, history: History, starts_on: dt.date
) -> float | None:
    """De dónde se parte: la foto de la semana en que empieza o, si no la hay, lo de hoy."""
    known = [
        (day, value)
        for week, past in history
        if (day := _monday(week)) <= starts_on and (value := kpi_value(kpi, past).value) is not None
    ]
    if known and (starts_on - known[-1][0]).days < 14:
        return known[-1][1]
    return kpi_value(kpi, metrics).value


def with_start(
    result: KeyResult,
    kpis: Mapping[str, Kpi],
    metrics: Metrics,
    history: History,
    starts_on: dt.date,
) -> KeyResult:
    """El resultado con su punto de partida, si le falta y ya se puede saber."""
    kpi = kpis.get(result.kpi) if result.kpi else None
    if result.start is not None or kpi is None:
        return result
    return result.model_copy(update={"start": value_at_start(kpi, metrics, history, starts_on)})


def assess(
    results: Sequence[KeyResult],
    kpis: Mapping[str, Kpi],
    metrics: Metrics,
    history: History,
    *,
    starts_on: dt.date,
    ends_on: dt.date,
    today: dt.date,
    is_closed: bool = False,
) -> Standing:
    """Cómo va hoy y cómo ha ido cada semana. Lo pasado se recalcula con las fotos guardadas."""
    state = state_of(starts_on, ends_on, today, is_closed=is_closed)
    results = [with_start(r, kpis, metrics, history, starts_on) for r in results]
    # Cerrado, se juzga con el plazo entero: es el resultado, no un punto intermedio.
    elapsed = 100.0 if is_closed else elapsed_pct(starts_on, ends_on, today)

    def of(result: KeyResult) -> Kpi | None:
        return kpis.get(result.kpi) if result.kpi else None

    def now(result: KeyResult) -> float | None:
        if is_closed or (state is GoalState.ENDED and result.final is not None):
            return result.final
        if result.kpi is None:
            return _logged(result, today)
        kpi = of(result)
        # Un KPI propio que alguien borró deja el resultado sin medida, no en cero.
        return kpi_value(kpi, metrics).value if kpi is not None else None

    weeks = [
        (day, past)
        for week, past in history
        if starts_on <= (day := _monday(week)) <= min(today, ends_on)
    ]
    series: dict[str, list[Reading]] = {r.id: [] for r in results}
    points: list[Point] = []
    for day, past in weeks:
        measured = []
        for result in results:
            kpi = of(result)
            if result.kpi is None:
                value = _logged(result, day)
            else:
                value = kpi_value(kpi, past).value if kpi is not None else None
            if value is not None:
                series[result.id].append(Reading(on=day, value=value))
            measured.append(measure(result, kpi, value, elapsed_pct(starts_on, ends_on, day)))
        points += _point(day, measured)

    current = [measure(r, of(r), now(r), elapsed) for r in results]
    last = min(today, ends_on)
    if state is not GoalState.UPCOMING:
        for item in current:
            if item.value is not None:
                series[item.result.id].append(Reading(on=last, value=item.value))
        points += _point(last, current)
    else:
        # Antes de empezar no va ni bien ni mal, ni se espera nada.
        unset = HealthStatus.UNKNOWN
        current = [
            replace(r, is_met=False, progress=None, expected=0.0, status=unset) for r in current
        ]
    known = [r for r in current if r.progress is not None]
    return Standing(
        state=state,
        results=tuple(replace(r, series=tuple(series[r.result.id])) for r in current),
        progress=_mean([r.progress for r in known]),
        expected=_mean([r.expected for r in known]) or 0.0,
        status=_worst([r.status for r in current]),
        points=tuple(points),
    )


def _mean(values: Sequence[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def _point(day: dt.date, measured: Sequence[Measured]) -> list[Point]:
    known = [m for m in measured if m.progress is not None]
    progress, expected = _mean([m.progress for m in known]), _mean([m.expected for m in known])
    return [Point(day, progress, expected)] if progress is not None and expected is not None else []


# ── En palabras ─────────────────────────────────────────────────────────────
def describe_result(item: Measured, currency: str) -> str:
    """«Entregas a tiempo: 78 %, y el objetivo es 90 % (partía de 70 %)»."""
    result = item.result
    target = fmt.quantity(result.target, result.unit, currency)
    if item.value is None:
        return f"{result.name}: sin datos todavía. El objetivo es {target}"
    text = f"{result.name}: {fmt.quantity(item.value, result.unit, currency)}"
    if item.progress is None:
        return f"{text} ahora, y el objetivo es {target}"
    if item.is_met:
        return f"{text}, conseguido (el objetivo es {target})"
    bound = "como mínimo" if item.direction == "up" else "como máximo"
    if item.is_upkeep:
        return f"{text}, y hay que mantener {bound} {target}"
    start = fmt.quantity(result.start, result.unit, currency)
    return f"{text}, y el objetivo es {target} (partía de {start})"


def describe_missing(item: Measured, currency: str) -> str | None:
    """«subir «Entregas a tiempo» 12 puntos», o None si no falta nada o no se sabe."""
    result = item.result
    if item.is_met or item.value is None:
        return None
    unit = "points" if result.unit in ("pct", "chance") else result.unit
    gap = abs(result.target - item.value)
    if not any(c in "123456789" for c in fmt.quantity(gap, unit, currency)):
        # Por menos de lo que se enseña: decir «0 puntos» no explicaría nada.
        return f"{'subir' if item.direction == 'up' else 'bajar'} algo «{result.name}»"
    verb = "subir" if item.direction == "up" else "bajar"
    return f"{verb} «{result.name}» {fmt.quantity(gap, unit, currency)}"


def describe_goal(standing: Standing, starts_on: dt.date, ends_on: dt.date) -> str:
    """Una frase con el avance, el plazo y qué lo frena."""
    if standing.state is GoalState.UPCOMING:
        return f"Empieza el {fmt.short_date(starts_on)}."
    if standing.progress is None:
        return "Todavía no se puede medir: faltan datos de sus resultados."
    done = fmt.quantity(standing.progress, "pct")
    late = standing.holding_back
    if standing.state is not GoalState.ACTIVE:
        met = sum(r.is_met for r in standing.results)
        reached = plural(met, "resultado conseguido", "resultados conseguidos")
        ended = "Se cerró" if standing.state is GoalState.CLOSED else "Terminó su plazo"
        return f"{ended} con un {done} de avance: {reached} de {len(standing.results)}."
    due = fmt.short_date(ends_on)
    if late is None:
        if all(r.is_met for r in standing.results):
            return f"Conseguido antes de que acabe el plazo, el {due}."
        text = f"Lleva un {done} de avance y va a tiempo para el {due}."
    elif late.is_upkeep:
        text = f"Lleva un {done} de avance. «{late.result.name}» ha empeorado."
    else:
        points = plural(round(late.gap), "punto", "puntos")
        text = f"Lleva un {done} de avance. Lo frena «{late.result.name}», {points} por detrás."
    if standing.unknown:
        text += f" {plural(standing.unknown, 'resultado', 'resultados')} sin datos."
    return text
