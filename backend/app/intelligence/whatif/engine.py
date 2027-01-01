"""Simulador What-If.

Aplica cambios a una copia del plan y vuelve a ejecutar el mismo motor con las
mismas muestras aleatorias. No pregunta a un modelo predictivo qué pasaría: ese
modelo no sabe de intervenciones (docs/05 §5).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import formatting as fmt
from app.intelligence.analysis import ProjectAnalysis, analyze
from app.intelligence.grading import plural
from app.intelligence.health.engine import ProjectData
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.network import Adjustments, CapacityWindow
from app.schemas.domain import TaskRow, TaskStatus

# Una incorporación no rinde desde el primer día.
RAMP_UP_WORKDAYS = 10
RAMP_UP_RATE = 0.5


class ScenarioError(ValueError):
    """El escenario no se puede aplicar. El mensaje se muestra al usuario."""


class _Change(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Window(_Change):
    start: dt.date
    end: dt.date

    @model_validator(mode="after")
    def _ordered(self) -> _Window:
        if self.end < self.start:
            raise ValueError("La fecha de fin es anterior a la de inicio.")
        return self


class RemoveResource(_Window):
    """Una persona deja de estar disponible durante un periodo."""

    kind: Literal["remove_resource"] = "remove_resource"
    resource: str = Field(max_length=120)
    # redistribute: el resto absorbe su trabajo · pause: sus tareas esperan.
    mode: Literal["redistribute", "pause"] = "redistribute"


class AddCapacity(_Window):
    """Se incorpora una persona durante un periodo."""

    kind: Literal["add_capacity"] = "add_capacity"
    role: str | None = Field(default=None, max_length=80)


class DelayTask(_Change):
    kind: Literal["delay_task"] = "delay_task"
    task: str = Field(max_length=40)
    workdays: int = Field(ge=1, le=250)


class ResolveBlock(_Change):
    kind: Literal["resolve_block"] = "resolve_block"
    task: str = Field(max_length=40)
    on: dt.date


class ScaleEffort(_Change):
    """Cambia el trabajo pendiente de una tarea, una fase o todo el plan."""

    kind: Literal["scale_effort"] = "scale_effort"
    task: str | None = Field(default=None, max_length=40)
    phase: str | None = Field(default=None, max_length=80)
    pct: float = Field(ge=-90, le=300)


class DropTask(_Change):
    kind: Literal["drop_task"] = "drop_task"
    task: str = Field(max_length=40)


class MoveDeadline(_Change):
    kind: Literal["move_deadline"] = "move_deadline"
    end: dt.date


Change = Annotated[
    RemoveResource | AddCapacity | DelayTask | ResolveBlock | ScaleEffort | DropTask | MoveDeadline,
    Field(discriminator="kind"),
]


@dataclass(frozen=True, slots=True)
class WhatIfResult:
    baseline: ProjectAnalysis
    scenario: ProjectAnalysis
    changes: tuple[str, ...]
    assumptions: tuple[str, ...]
    baseline_load: float | None
    scenario_load: float | None


class _Builder:
    def __init__(self, data: ProjectData, calendar: WorkCalendar) -> None:
        self.data = data
        self.calendar = calendar
        self.tasks = {t.task_id: t for t in data.tasks}
        self.hold: dict[str, float] = {}
        self.effort: dict[str, float] = {}
        self.capacity: dict[str, list[CapacityWindow]] = {}
        self.committed_end = data.committed_end
        self.described: list[str] = []
        self.notes: list[str] = []
        self.headcount = float(len(data.resources))

    # ── Ayudas ──────────────────────────────────────────────────────────
    def _task(self, key: str) -> TaskRow:
        task = self.tasks.get(key)
        if task is None:
            raise ScenarioError(f"La tarea «{key}» no existe en este proyecto.")
        if not task.is_open:
            raise ScenarioError(f"La tarea «{key}» ya está cerrada: cambiarla no tiene efecto.")
        return task

    def _note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def _share(self, names: Sequence[str], window: CapacityWindow) -> None:
        for name in names:
            self.capacity.setdefault(name, []).append(window)

    # ── Cambios ─────────────────────────────────────────────────────────
    def apply(self, change: Change) -> None:
        match change:
            case RemoveResource():
                self._remove_resource(change)
            case AddCapacity():
                self._add_capacity(change)
            case DelayTask():
                task = self._task(change.task)
                self.hold[change.task] = self.hold.get(change.task, 0) + change.workdays
                days = plural(change.workdays, "día laborable", "días laborables")
                self.described.append(f"«{task.task}» se retrasa {days}")
            case ResolveBlock():
                self._resolve_block(change)
            case ScaleEffort():
                self._scale_effort(change)
            case DropTask():
                task = self._task(change.task)
                self.tasks[change.task] = task.model_copy(update={"status": TaskStatus.CANCELLED})
                self.described.append(f"«{task.task}» sale del alcance")
                self._note("Las tareas que dependían de una eliminada dejan de esperarla.")
            case MoveDeadline():
                self.committed_end = change.end
                self.described.append(f"La fecha comprometida pasa al {fmt.short_date(change.end)}")

    def _remove_resource(self, change: RemoveResource) -> None:
        team = [r.resource for r in self.data.resources]
        owners = {t.owner for t in self.tasks.values() if t.owner}
        if change.resource not in team and change.resource not in owners:
            raise ScenarioError(f"«{change.resource}» no forma parte del equipo del proyecto.")
        period = f"del {fmt.short_date(change.start)} al {fmt.short_date(change.end)}"
        others = [name for name in team if name != change.resource]
        if change.mode == "pause" or not others:
            self._share([change.resource], CapacityWindow(change.start, change.end, 0.0))
            self.described.append(f"{change.resource} no está disponible {period}")
            self._note("Las tareas de quien se ausenta esperan a su vuelta.")
            return
        rate = len(others) / (len(others) + 1)
        everyone = [*others, change.resource]
        self._share(everyone, CapacityWindow(change.start, change.end, rate))
        self.headcount -= 1
        self.described.append(f"{change.resource} sale del equipo {period}")
        self._note("El resto del equipo absorbe su carga a partes iguales y con el mismo perfil.")

    def _add_capacity(self, change: AddCapacity) -> None:
        team = list(self.data.resources)
        if not team:
            raise ScenarioError("El proyecto no tiene equipo cargado: no se puede ampliar.")
        same_role = [r.resource for r in team if change.role and r.role == change.role]
        if change.role and not same_role:
            raise ScenarioError(f"Nadie en el equipo tiene el perfil «{change.role}».")
        names = same_role or [r.resource for r in team]
        ramp_end = self.calendar.shift(change.start, RAMP_UP_WORKDAYS - 1)
        boost = 1 / len(names)
        first_end = min(ramp_end, change.end)
        slow, full = 1 + boost * RAMP_UP_RATE, 1 + boost
        self._share(names, CapacityWindow(change.start, first_end, slow))
        if change.end > ramp_end:
            after = self.calendar.shift(ramp_end, 1)
            self._share(names, CapacityWindow(after, change.end, full))
        self.headcount += 1
        who = f"una persona más de {change.role}" if change.role else "una persona más"
        self.described.append(
            f"Se incorpora {who} del {fmt.short_date(change.start)} al {fmt.short_date(change.end)}"
        )
        self._note(
            f"Quien se incorpora rinde al {RAMP_UP_RATE:.0%} los primeros "
            f"{RAMP_UP_WORKDAYS} días laborables.".replace("%", "\u00a0%")
        )
        self._note("El trabajo se puede repartir entre las personas del mismo perfil.")

    def _resolve_block(self, change: ResolveBlock) -> None:
        task = self._task(change.task)
        if task.status is not TaskStatus.BLOCKED:
            raise ScenarioError(f"La tarea «{change.task}» no está bloqueada.")
        started = (task.progress_pct or 0) > 0 or bool(task.actual_hours)
        status = TaskStatus.IN_PROGRESS if started else TaskStatus.NOT_STARTED
        update = {"status": status, "blocked_since": None}
        self.tasks[change.task] = task.model_copy(update=update)
        if change.on > self.data.as_of:
            wait = self.calendar.count(self.data.as_of, change.on) - 1
            self.hold[change.task] = self.hold.get(change.task, 0) + max(0, wait)
        self.described.append(f"«{task.task}» se desbloquea el {fmt.short_date(change.on)}")

    def _scale_effort(self, change: ScaleEffort) -> None:
        opened = [t for t in self.tasks.values() if t.is_open and not t.milestone]
        if change.task:
            task = self._task(change.task)
            targets, name = [task], f"«{task.task}»"
        elif change.phase:
            targets, name = (
                [t for t in opened if t.phase == change.phase],
                f"la fase {change.phase}",
            )
            if not targets:
                raise ScenarioError(f"La fase «{change.phase}» no tiene tareas abiertas.")
        else:
            targets, name = opened, "todo el plan"
        factor = 1 + change.pct / 100
        for task in targets:
            self.effort[task.task_id] = self.effort.get(task.task_id, 1.0) * factor
        verb = "aumenta" if change.pct >= 0 else "baja"
        size = fmt.quantity(abs(change.pct), "pct")
        self.described.append(f"El trabajo pendiente de {name} {verb} un {size}")

    def result(self) -> tuple[ProjectData, Adjustments]:
        data = dataclasses.replace(
            self.data, tasks=tuple(self.tasks.values()), committed_end=self.committed_end
        )
        return data, Adjustments(
            hold=self.hold,
            effort=self.effort,
            capacity={k: tuple(v) for k, v in self.capacity.items()},
        )


def _load(data: ProjectData, headcount: float) -> float | None:
    allocations = [r.allocation_pct for r in data.resources if r.allocation_pct is not None]
    if not allocations or headcount <= 0:
        return None
    return round(sum(allocations) / headcount, 1)


def simulate(
    baseline: ProjectAnalysis,
    changes: Sequence[Change],
    *,
    seed_name: str,
    calendar: WorkCalendar | None = None,
    tolerance_workdays: int | None = None,
) -> WhatIfResult:
    if not changes:
        raise ScenarioError("Añade al menos un cambio para simular.")
    calendar = calendar or WorkCalendar()
    # La línea base se compara contra la misma fecha comprometida que usa hoy.
    committed = baseline.schedule.committed_finish
    data = dataclasses.replace(baseline.data, committed_end=committed)
    builder = _Builder(data, calendar)
    for change in changes:
        builder.apply(change)
    modified, adjustments = builder.result()
    scenario = analyze(
        modified,
        seed_name=seed_name,
        calendar=calendar,
        tolerance_workdays=tolerance_workdays,
        adjustments=adjustments,
    )
    return WhatIfResult(
        baseline=baseline,
        scenario=scenario,
        changes=tuple(builder.described),
        assumptions=(
            *builder.notes,
            "Las dependencias externas y el resto del plan no cambian.",
            "Es una simulación sobre el plan actual, no una predicción del resultado real.",
        ),
        baseline_load=_load(data, len(data.resources)),
        scenario_load=_load(modified, builder.headcount),
    )
