"""Proyección determinista del plan: fechas previstas, holgura y ruta crítica."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from app.intelligence.grading import plural
from app.intelligence.schedule.calendar import whole_days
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
    # Cuándo empieza el trabajo que queda: en algo bloqueado, no es hoy.
    resume: dt.date
    finish: dt.date
    progress_pct: float
    progress_source: ProgressSource
    # Días laborables que puede retrasarse sin mover el fin del proyecto.
    float_days: float
    critical: bool
    # Días laborables entre el fin planificado y el previsto. Negativo = adelanto.
    slip_days: int
    # True = `start` y `finish` son un supuesto del cálculo: no se enseñan como previsión.
    supposed: bool


@dataclass(frozen=True, slots=True)
class ScheduleResult:
    as_of: dt.date
    tasks: tuple[ScheduledTask, ...]
    # None si no se sabe cuándo se hace nada de lo pendiente.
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
    undated = [n for n in network.open_nodes if n.key in network.supposed]
    if undated:
        one = len(undated) == 1
        notes.append(
            f"{plural(len(undated), 'tarea sin fechas', 'tareas sin fechas')}: se supone que "
            f"{'puede empezar ya y que dura' if one else 'pueden empezar ya y que duran'} lo "
            "que dicen sus horas o, sin ellas, un día."
        )
    if network.capacity:
        notes.append("Se descuentan las ausencias y la sobrecarga de cada responsable.")
    return tuple(notes)


@dataclass(frozen=True, slots=True)
class Passes:
    """Paso hacia delante y hacia atrás de cada tarea, en días laborables."""

    start: tuple[float, ...]
    resume: tuple[float, ...]
    finish: tuple[float, ...]
    # Lo más tarde que puede acabar sin mover el fin del proyecto.
    latest: tuple[float, ...]

    @property
    def end(self) -> float:
        return max(self.finish)

    def latest_start(self, i: int) -> float:
        return self.latest[i] - (self.finish[i] - self.resume[i])


def project_dates(network: Network) -> Passes:
    waits = {
        i: np.array([DEFAULT_BLOCK_WAIT])
        for i, n in enumerate(network.nodes)
        if n.row.status is TaskStatus.BLOCKED
    }
    result = forward(network, block_wait=waits)
    start, resume, finish = (
        tuple(float(x[0]) for x in times) for times in (result.start, result.resume, result.finish)
    )
    latest = [max(finish)] * len(network.nodes)
    for i in range(len(network.nodes) - 1, -1, -1):
        node = network.nodes[i]
        if node.is_done:
            continue
        latest_start = latest[i] - (finish[i] - resume[i])
        for p in node.preds:
            latest[p] = min(latest[p], latest_start)
    return Passes(start, resume, finish, tuple(latest))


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

    passes = project_dates(network)
    is_projected = network.can_be_projected
    scheduled = []
    for i, node in enumerate(network.nodes):
        slack = passes.latest[i] - passes.finish[i]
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
                    network.grid.finish_date(passes.start[i])
                    if node.row.milestone
                    else network.grid.start_date(passes.start[i])
                ),
                resume=(
                    network.grid.finish_date(passes.finish[i])
                    if node.row.milestone
                    else network.grid.start_date(passes.resume[i])
                ),
                finish=network.grid.finish_date(passes.finish[i]),
                progress_pct=round(node.progress * 100, 1),
                progress_source=node.progress_source,
                float_days=0.0 if node.is_done else round(max(0.0, slack), 1),
                critical=is_projected and not node.is_done and slack < 0.5,
                # Se compara el día en que acaba, no la hora. Sin fecha no hay retraso que medir.
                slip_days=(
                    whole_days(passes.finish[i]) - round(node.planned_finish)
                    if node.has_dates
                    else 0
                ),
                supposed=node.key in network.supposed,
            )
        )

    planned_ends = [t.planned_end for t in tasks if t.planned_end and t.status != "CANCELLED"]
    critical = sorted((t for t in scheduled if t.critical), key=lambda t: (t.start, t.finish))
    return ScheduleResult(
        as_of=as_of,
        tasks=tuple(scheduled),
        projected_finish=network.grid.finish_date(passes.end) if is_projected else None,
        committed_finish=committed_end or max(planned_ends, default=None),
        critical_path=tuple(t.key for t in critical),
        issues=network.issues,
        assumptions=_assumptions(network),
    )
