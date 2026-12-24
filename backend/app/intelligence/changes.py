"""Qué ha cambiado en un proyecto durante los últimos días.

Lo usan el informe semanal y el copiloto. Compara los datos de hoy con sus propias
fechas y con la foto semanal más cercana al inicio del periodo.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.kpi.catalog import Kpi, builtin_kpis
from app.intelligence.kpi.formula import evaluate
from app.models import ProjectSnapshot
from app.schemas.domain import (
    HealthDimension,
    HealthStatus,
    RegisterRow,
    RiskRow,
    TaskRow,
    TaskStatus,
)

# Con qué KPIs se cuenta una semana, por orden de interés.
_KPIS = ("progress", "delay_probability", "spi", "cpi", "blocked", "overdue_ratio")


@dataclass(frozen=True, slots=True)
class HealthChange:
    # None = el estado general.
    dimension: HealthDimension | None
    before: HealthStatus
    now: HealthStatus


@dataclass(frozen=True, slots=True)
class KpiChange:
    kpi: Kpi
    before: float
    now: float


@dataclass(frozen=True, slots=True)
class RecentChanges:
    since: dt.date
    until: dt.date
    finished: tuple[TaskRow, ...]
    blocked: tuple[TaskRow, ...]
    # Vencieron dentro del periodo y siguen abiertas.
    overdue: tuple[TaskRow, ...]
    new_risks: tuple[RiskRow, ...]
    opened: tuple[RegisterRow, ...]
    closed: tuple[RegisterRow, ...]
    # Fecha de la foto con la que se comparan estado y KPIs. None si no hay.
    compared_with: dt.date | None
    health: tuple[HealthChange, ...]
    kpis: tuple[KpiChange, ...]

    @property
    def is_empty(self) -> bool:
        return not (
            self.finished
            or self.blocked
            or self.overdue
            or self.new_risks
            or self.opened
            or self.closed
            or self.health
            or self.kpis
        )


def _health(analysis: ProjectAnalysis, snapshot: ProjectSnapshot) -> tuple[HealthChange, ...]:
    changes = []
    before = HealthStatus(snapshot.health.get("overall", "UNKNOWN"))
    if before is not analysis.health.overall:
        changes.append(HealthChange(None, before, analysis.health.overall))
    known = snapshot.health.get("dimensions", {})
    for item in analysis.health.dimensions:
        past = HealthStatus(known.get(item.dimension.value, "UNKNOWN"))
        if past is not item.status:
            changes.append(HealthChange(item.dimension, past, item.status))
    return tuple(changes)


def _kpis(analysis: ProjectAnalysis, snapshot: ProjectSnapshot) -> tuple[KpiChange, ...]:
    changes = []
    for key in _KPIS:
        kpi = builtin_kpis()[key]
        before = evaluate(kpi.formula, snapshot.metrics)
        now = evaluate(kpi.formula, analysis.metrics)
        if before is not None and now is not None and abs(now - before) > 1e-6:
            changes.append(KpiChange(kpi, before, now))
    return tuple(changes)


def recent_changes(
    analysis: ProjectAnalysis, snapshots: Sequence[ProjectSnapshot] = (), days: int = 7
) -> RecentChanges:
    today = analysis.data.as_of
    since = today - dt.timedelta(days=days)

    def recent(day: dt.date | None) -> bool:
        return day is not None and since <= day <= today

    tasks, register = analysis.data.tasks, analysis.data.register or ()
    base = min(snapshots, key=lambda s: abs((s.taken_on - since).days), default=None)
    return RecentChanges(
        since=since,
        until=today,
        finished=tuple(t for t in tasks if t.status is TaskStatus.DONE and recent(t.actual_end)),
        blocked=tuple(
            t for t in tasks if t.status is TaskStatus.BLOCKED and recent(t.blocked_since)
        ),
        overdue=tuple(
            t for t in tasks if t.is_open and recent(t.planned_end) and t.days_late(today) > 0
        ),
        new_risks=tuple(r for r in analysis.data.risks if r.is_open and recent(r.identified_on)),
        opened=tuple(i for i in register if recent(i.raised_on)),
        closed=tuple(i for i in register if not i.is_open and recent(i.closed_on)),
        compared_with=base.taken_on if base else None,
        health=_health(analysis, base) if base else (),
        kpis=_kpis(analysis, base) if base else (),
    )
