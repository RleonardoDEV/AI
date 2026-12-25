"""Gestión del valor ganado (EVM).

Con presupuesto se calcula en moneda. Sin él, en horas estimadas: SPI y CPI
siguen siendo válidos, y la unidad viaja con el resultado para no confundirlos.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from app.intelligence.schedule.network import Network, Node
from app.schemas.domain import BudgetRow


@dataclass(frozen=True, slots=True)
class PlannedPoint:
    date: dt.date
    planned_value: float


@dataclass(frozen=True, slots=True)
class EvmResult:
    unit: Literal["currency", "hours"]
    currency: str | None
    # Presupuesto al cierre, valor planificado, valor ganado y coste real.
    bac: float
    pv: float
    ev: float
    ac: float
    # Trabajo total, hecho y previsto a hoy, en horas (o días si no hay horas).
    planned_work: float
    earned_work: float
    scheduled_work: float
    # False si alguna tarea en curso no declara avance y se ha estimado.
    progress_is_declared: bool
    curve: tuple[PlannedPoint, ...]

    @property
    def spi(self) -> float | None:
        return self.ev / self.pv if self.pv > 0 else None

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


def _weights(nodes: Sequence[Node]) -> list[float]:
    hours = [0.0 if n.row.milestone else (n.row.estimated_hours or 0.0) for n in nodes]
    if sum(hours) > 0:
        return hours
    return [n.duration for n in nodes]


def _scheduled_fraction(node: Node, time: float) -> float:
    """Parte que debería estar hecha según la línea base o, sin ella, según el plan."""
    start, finish = node.window
    if finish <= start:
        return 1.0 if time >= finish else 0.0
    return float(np.clip((time - start) / (finish - start), 0.0, 1.0))


def compute_evm(network: Network, budget: Sequence[BudgetRow]) -> EvmResult | None:
    nodes = network.nodes
    weights = _weights(nodes)
    total = sum(weights)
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
    # Hoy cuenta como día trabajado: se compara con el plan al cierre del día.
    today = network.grid.finish_time(network.as_of)
    scheduled = sum(w * _scheduled_fraction(n, today) for w, n in zip(weights, nodes, strict=True))
    earned = sum(w * n.progress for w, n in zip(weights, nodes, strict=True))

    first = min(n.window[0] for n in nodes)
    last = max(n.window[1] for n in nodes)
    steps = np.unique(np.append(np.arange(np.floor(first), last, 5.0), last))
    curve = tuple(
        PlannedPoint(
            date=network.grid.start_date(t) if t == first else network.grid.finish_date(t),
            planned_value=round(
                bac
                * sum(w * _scheduled_fraction(n, t) for w, n in zip(weights, nodes, strict=True))
                / total,
                2,
            ),
        )
        for t in (float(x) for x in steps)
    )
    inferred = [n for n in network.open_nodes if n.progress_source in ("hours", "elapsed", "none")]
    currencies = {b.currency for b in budget if b.currency}
    return EvmResult(
        unit="currency" if in_currency else "hours",
        currency=next(iter(currencies)) if len(currencies) == 1 else None,
        bac=bac,
        pv=bac * scheduled / total,
        ev=bac * earned / total,
        ac=actual,
        planned_work=total,
        earned_work=earned,
        scheduled_work=scheduled,
        progress_is_declared=not inferred,
        curve=curve,
    )
