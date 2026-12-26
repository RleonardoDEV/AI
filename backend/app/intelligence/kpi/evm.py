"""Gestión del valor ganado (EVM).

Con presupuesto se calcula en moneda; sin él, en horas. SPI y CPI siguen siendo válidos,
y la unidad viaja con el resultado para no confundirlos.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from app.intelligence.schedule.network import HOURS_PER_DAY, Network, Node
from app.schemas.domain import BudgetRow


@dataclass(frozen=True, slots=True)
class PlannedPoint:
    date: dt.date
    planned_value: float


@dataclass(frozen=True, slots=True)
class EvmResult:
    unit: Literal["currency", "hours"]
    currency: str | None
    # Presupuesto al cierre, valor planificado, valor ganado y coste real. Sin una sola fecha
    # en el plan no hay valor planificado: nadie ha dicho cuándo tocaba hacer nada.
    bac: float
    pv: float | None
    ev: float
    ac: float
    # Trabajo total, hecho y previsto a hoy, en horas.
    planned_work: float
    earned_work: float
    scheduled_work: float | None
    # False si no hay ni presupuesto ni horas estimadas: con la duración de las tareas se
    # sabe cuánto se avanza, pero no hay coste del que hablar.
    has_estimates: bool
    # Las que se cuentan por los días que duran.
    tasks_without_hours: int
    # False si alguna tarea en curso no declara avance y se ha estimado.
    progress_is_declared: bool

    @property
    def spi(self) -> float | None:
        return self.ev / self.pv if self.pv else None

    @property
    def cpi(self) -> float | None:
        return self.ev / self.ac if self.ac > 0 else None

    @property
    def eac(self) -> float | None:
        cpi = self.cpi
        return self.bac / cpi if cpi else None

    @property
    def eac_variance_pct(self) -> float | None:
        eac = self.eac
        return 100 * (eac - self.bac) / self.bac if eac is not None and self.bac > 0 else None


def _work(node: Node) -> float:
    """Horas de la tarea y, si nadie las ha estimado, una jornada por cada día que dura.

    Con cero, una tarea sin horas en un plan que sí las lleva no contaría para el avance.
    """
    if node.row.milestone:
        return 0.0
    return node.row.estimated_hours or node.duration * HOURS_PER_DAY


@dataclass(frozen=True, slots=True)
class _Plan:
    """Lo que tocaría llevar hecho en cada momento: según la línea base o, sin ella, el plan."""

    nodes: tuple[Node, ...]
    first: float
    today: float
    last: float

    @classmethod
    def of(cls, network: Network) -> _Plan | None:
        """Nada si ninguna tarea tiene fechas: no hay un plan con el que comparar."""
        windows = [n.window for n in network.nodes if n.reference or n.has_dates]
        if not windows:
            return None
        return cls(
            nodes=tuple(network.nodes),
            first=min(start for start, _ in windows),
            # Hoy cuenta como día trabajado: se compara con el plan al cierre del día.
            today=network.grid.finish_time(network.as_of),
            last=max(finish for _, finish in windows),
        )

    def due(self, time: float) -> float:
        return sum(_work(n) * self._share(n, time) for n in self.nodes)

    def _share(self, node: Node, time: float) -> float:
        if node.reference is None and not node.has_dates:
            return self._undated(node.progress, time)
        start, finish = node.window
        if finish <= start:
            return 1.0 if time >= finish else 0.0
        return float(np.clip((time - start) / (finish - start), 0.0, 1.0))

    def _undated(self, progress: float, time: float) -> float:
        """Lo que no tiene fechas no va ni tarde ni pronto: hoy se le pide lo que ya lleva."""
        if time >= self.last > self.today:
            return 1.0
        if time >= self.today:
            ahead = self.last - self.today
            return progress + (1 - progress) * ((time - self.today) / ahead if ahead > 0 else 0)
        if time <= self.first:
            return 0.0
        return progress * (time - self.first) / (self.today - self.first)


def compute_evm(network: Network, budget: Sequence[BudgetRow]) -> EvmResult | None:
    nodes = network.nodes
    total = sum(map(_work, nodes))
    if total <= 0:
        return None

    planned_amount = sum(b.planned_amount or 0 for b in budget)
    in_currency = planned_amount > 0
    bac = planned_amount if in_currency else total
    actual = (
        sum(b.actual_amount or 0 for b in budget)
        if in_currency
        else sum(n.row.actual_hours or 0 for n in nodes)
    )
    plan = _Plan.of(network)
    scheduled = plan.due(plan.today) if plan else None
    earned = sum(_work(n) * n.progress for n in nodes)
    inferred = [n for n in network.open_nodes if n.progress_source in ("hours", "elapsed", "none")]
    currencies = {b.currency for b in budget if b.currency}
    return EvmResult(
        unit="currency" if in_currency else "hours",
        currency=next(iter(currencies)) if len(currencies) == 1 else None,
        bac=bac,
        pv=bac * scheduled / total if scheduled is not None else None,
        ev=bac * earned / total,
        ac=actual,
        planned_work=total,
        earned_work=earned,
        scheduled_work=scheduled,
        has_estimates=in_currency or any(n.row.estimated_hours for n in nodes),
        tasks_without_hours=sum(not (n.row.milestone or n.row.estimated_hours) for n in nodes),
        progress_is_declared=not inferred,
    )


def planned_curve(
    network: Network, evm: EvmResult, known: Iterable[dt.date] = ()
) -> tuple[PlannedPoint, ...]:
    """Lo previsto semana a semana, de la primera a la última fecha del plan.

    Pasa por los días de los que se sabe lo que se llevaba hecho (`known`) y por hoy: las dos
    líneas se dibujan sobre los mismos puntos y a ninguna le quedan huecos.
    """
    plan = _Plan.of(network)
    if plan is None:
        return ()
    grid = network.grid
    start, end = grid.start_date(plan.first), grid.finish_date(plan.last)
    seen = {*known, network.as_of}
    days = {start, end, *seen}
    week = dt.timedelta(days=7)
    day = min(seen) - week
    while day > start:
        days.add(day)
        day -= week
    day = network.as_of + week
    while day < end:
        days.add(day)
        day += week

    def value(day: dt.date) -> float:
        # El primer día del plan parte de cero; los demás, al cierre.
        is_origin = day == start and day not in seen
        due = plan.due(plan.first if is_origin else grid.finish_time(day))
        return round(evm.bac * due / evm.planned_work, 2)

    return tuple(PlannedPoint(day, value(day)) for day in sorted(days))
