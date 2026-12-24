"""Proyección determinista del plan: fechas previstas, holgura y ruta crítica."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from app.intelligence.schedule.network import (
    Network,
    PlanIssue,
    ProgressSource,
    build_network,
    forward,
)
from app.schemas.domain import ResourceRow, TaskRow, TaskStatus

# Espera supuesta para una tarea bloqueada sin fecha de desbloqueo.
DEFAULT_BLOCK_WAIT = 5.0


@dataclass(frozen=True, slots=True)
class ScheduledTask:
    key: str
    title: str
    owner: str | None
    phase: str | None
    status: TaskStatus
    milestone: bool
    depends_on: tuple[str, ...]
    planned_start: dt.date | None
    planned_end: dt.date | None
    start: dt.date
    finish: dt.date
    progress_pct: float
    progress_source: ProgressSource
    # Días laborables que puede retrasarse sin mover el fin del proyecto.
    float_days: float
    critical: bool
    # Días laborables entre el fin planificado y el previsto. Negativo = adelanto.
    slip_days: int


@dataclass(frozen=True, slots=True)
class ScheduleResult:
    as_of: dt.date
    tasks: tuple[ScheduledTask, ...]
    projected_finish: dt.date | None
    committed_finish: dt.date | None
    critical_path: tuple[str, ...]
    issues: tuple[PlanIssue, ...]
    assumptions: tuple[str, ...]

    @property
    def slip_calendar_days(self) -> int | None:
        if self.projected_finish is None or self.committed_finish is None:
            return None
        return (self.projected_finish - self.committed_finish).days

    def task(self, key: str) -> ScheduledTask | None:
        return next((t for t in self.tasks if t.key == key), None)


def _assumptions(network: Network) -> tuple[str, ...]:
    notes = ["Semana laboral de lunes a viernes."]
    blocked = [n for n in network.nodes if n.row.status is TaskStatus.BLOCKED]
    if blocked:
        notes.append(
            f"Las tareas bloqueadas se retoman en {DEFAULT_BLOCK_WAIT:.0f} días laborables."
        )
    inferred = [n for n in network.open_nodes if n.progress_source in ("hours", "elapsed")]
    if inferred:
        notes.append(
            f"{len(inferred)} tareas sin avance declarado: se estima por horas o tiempo consumido."
        )
    if network.capacity:
        notes.append("Se descuentan las ausencias y la sobrecarga de cada responsable.")
    return tuple(notes)


def plan_schedule(
    tasks: Sequence[TaskRow],
    as_of: dt.date,
    *,
    committed_end: dt.date | None = None,
    resources: Sequence[ResourceRow] = (),
    network: Network | None = None,
) -> ScheduleResult:
    network = network or build_network(tasks, as_of, resources=resources)
    if not network.nodes:
        return ScheduleResult(as_of, (), None, committed_end, (), network.issues, ())

    waits = {
        i: np.array([DEFAULT_BLOCK_WAIT])
        for i, n in enumerate(network.nodes)
        if n.row.status is TaskStatus.BLOCKED
    }
    result = forward(network, block_wait=waits)
    finish = [float(f[0]) for f in result.finish]
    resume = [float(r[0]) for r in result.resume]
    end = max(finish)

    # Paso hacia atrás: lo más tarde que puede acabar cada tarea abierta.
    latest = [end] * len(network.nodes)
    for i in range(len(network.nodes) - 1, -1, -1):
        node = network.nodes[i]
        if node.is_done:
            continue
        latest_start = latest[i] - (finish[i] - resume[i])
        for p in node.preds:
            latest[p] = min(latest[p], latest_start)

    scheduled = []
    for i, node in enumerate(network.nodes):
        slack = latest[i] - finish[i]
        scheduled.append(
            ScheduledTask(
                key=node.key,
                title=node.row.task,
                owner=node.row.owner,
                phase=node.row.phase,
                status=node.row.status,
                milestone=node.row.milestone,
                depends_on=node.row.depends_on,
                planned_start=node.row.planned_start,
                planned_end=node.row.planned_end,
                start=(
                    network.grid.finish_date(float(result.start[i][0]))
                    if node.row.milestone
                    else network.grid.start_date(float(result.start[i][0]))
                ),
                finish=network.grid.finish_date(finish[i]),
                progress_pct=round(node.progress * 100, 1),
                progress_source=node.progress_source,
                float_days=0.0 if node.is_done else round(max(0.0, slack), 1),
                critical=not node.is_done and slack < 0.5,
                slip_days=round(finish[i] - node.planned_finish),
            )
        )

    planned_ends = [t.planned_end for t in tasks if t.planned_end and t.status != "CANCELLED"]
    critical = sorted((t for t in scheduled if t.critical), key=lambda t: (t.start, t.finish))
    return ScheduleResult(
        as_of=as_of,
        tasks=tuple(scheduled),
        projected_finish=network.grid.finish_date(end),
        committed_finish=committed_end or max(planned_ends, default=None),
        critical_path=tuple(t.key for t in critical),
        issues=network.issues,
        assumptions=_assumptions(network),
    )
