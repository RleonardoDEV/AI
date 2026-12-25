"""Qué ha cambiado en un plan desde que se guardó una línea base.

Compara lo que se planificó, no lo que se ejecutó: una tarea que va tarde sin que nadie
haya tocado sus fechas no es un cambio de plan. Dónde acabará se da aparte.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app import formatting as fmt
from app.intelligence.grading import plural
from app.intelligence.health.engine import PlanReference
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.planner import ScheduleResult
from app.schemas.domain import BudgetRow, TaskRow, TaskStatus


class PlannedTask(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    title: str
    phase: str | None = None
    owner: str | None = None
    start: dt.date | None = None
    end: dt.date | None = None
    hours: float | None = None
    # Días de trabajo efectivo, si los calculó un reajuste.
    days: float | None = None
    milestone: bool = False


class PlanPhoto(BaseModel):
    """El plan en una fecha: lo que guarda una línea base. Sin lo cancelado."""

    model_config = ConfigDict(frozen=True)

    target_end: dt.date | None = None
    tasks: tuple[PlannedTask, ...] = ()
    budget: dict[str, float] = Field(default_factory=dict)

    @property
    def end(self) -> dt.date | None:
        return max((t.end for t in self.tasks if t.end), default=None)

    @property
    def hours(self) -> float | None:
        """None si el plan no lleva horas: no es lo mismo que cero."""
        known = [t.hours for t in self.tasks if t.hours is not None]
        return sum(known) if known else None

    def as_reference(self, name: str, taken_on: dt.date) -> PlanReference:
        return PlanReference(
            name=name,
            taken_on=taken_on,
            dates={
                t.key: (t.start or t.end, t.end)
                for t in self.tasks
                if t.end is not None and (t.start or t.end) is not None
            },
            hours=self.hours,
        )


def photograph(
    tasks: Sequence[TaskRow], budget: Sequence[BudgetRow], target_end: dt.date | None
) -> PlanPhoto:
    totals: dict[str, float] = {}
    for row in budget:
        name = row.category or "Sin categoría"
        totals[name] = round(totals.get(name, 0.0) + (row.planned_amount or 0), 2)
    return PlanPhoto(
        target_end=target_end,
        tasks=tuple(
            PlannedTask(
                key=t.task_id,
                title=t.task,
                phase=t.phase,
                owner=t.owner,
                start=t.planned_start,
                end=t.planned_end,
                hours=t.estimated_hours,
                days=t.effort_days,
                milestone=t.milestone,
            )
            for t in tasks
            if t.status is not TaskStatus.CANCELLED
        ),
        budget=totals,
    )


class ChangeKind(StrEnum):
    ADDED = "added"
    # Ya no está en el plan o se ha cancelado.
    REMOVED = "removed"
    DATES = "dates"
    HOURS = "hours"
    OWNER = "owner"
    TITLE = "title"


@dataclass(frozen=True, slots=True)
class TaskChange:
    key: str
    title: str
    milestone: bool
    kinds: tuple[ChangeKind, ...]
    before: PlannedTask | None
    after: PlannedTask | None
    # Días laborables que se ha movido el fin planificado.
    days: int | None
    # Cuándo acabó o cuándo se prevé que acabe.
    finish: dt.date | None


@dataclass(frozen=True, slots=True)
class BudgetChange:
    category: str
    before: float
    after: float


@dataclass(frozen=True, slots=True)
class PlanComparison:
    before: PlanPhoto
    after: PlanPhoto
    changes: tuple[TaskChange, ...]
    unchanged: int
    # Días laborables que se ha movido el fin planificado del proyecto.
    end_days: int | None
    projected_end: dt.date | None
    hours_added: float
    hours_removed: float
    hours_revised: float
    budget: tuple[BudgetChange, ...]

    def count(self, kind: ChangeKind) -> int:
        return sum(kind in c.kinds for c in self.changes)


def workdays_between(calendar: WorkCalendar, before: dt.date, after: dt.date) -> int:
    """Días laborables que se mueve una fecha. Negativo si se adelanta."""
    day = dt.timedelta(days=1)
    if after >= before:
        return calendar.count(before + day, after)
    return -calendar.count(after + day, before)


def _change(
    before: PlannedTask | None,
    after: PlannedTask | None,
    calendar: WorkCalendar,
    finish: dt.date | None,
) -> TaskChange | None:
    now = after or before
    assert now is not None
    days = None
    if before is None:
        kinds = [ChangeKind.ADDED]
    elif after is None:
        kinds = [ChangeKind.REMOVED]
    else:
        differs = {
            ChangeKind.DATES: (before.start, before.end) != (after.start, after.end),
            ChangeKind.HOURS: before.hours != after.hours,
            ChangeKind.OWNER: before.owner != after.owner,
            ChangeKind.TITLE: before.title != after.title,
        }
        kinds = [kind for kind, is_different in differs.items() if is_different]
        if before.end and after.end:
            days = workdays_between(calendar, before.end, after.end)
    if not kinds:
        return None
    return TaskChange(now.key, now.title, now.milestone, tuple(kinds), before, after, days, finish)


def compare_plans(
    before: PlanPhoto, after: PlanPhoto, schedule: ScheduleResult, calendar: WorkCalendar
) -> PlanComparison:
    """`schedule` es el plan de hoy proyectado: de él sale cuándo acaba cada tarea."""
    old = {t.key: t for t in before.tasks}
    new = {t.key: t for t in after.tasks}
    finish = {t.key: t.finish for t in schedule.tasks}
    changes = [
        change
        for key in [*new, *(k for k in old if k not in new)]
        if (change := _change(old.get(key), new.get(key), calendar, finish.get(key)))
    ]
    in_both = [(old[k], new[k]) for k in new if k in old]
    names = list(dict.fromkeys([*before.budget, *after.budget]))
    return PlanComparison(
        before=before,
        after=after,
        changes=tuple(changes),
        unchanged=len(in_both) - sum(c.before is not None and c.after is not None for c in changes),
        end_days=(
            workdays_between(calendar, before.end, after.end) if before.end and after.end else None
        ),
        projected_end=schedule.projected_finish,
        hours_added=sum(t.hours or 0 for k, t in new.items() if k not in old),
        hours_removed=sum(t.hours or 0 for k, t in old.items() if k not in new),
        hours_revised=sum((b.hours or 0) - (a.hours or 0) for a, b in in_both),
        budget=tuple(
            BudgetChange(n, before.budget.get(n, 0.0), after.budget.get(n, 0.0)) for n in names
        ),
    )


# ── En palabras ─────────────────────────────────────────────────────────────
def moved_text(days: int) -> str:
    amount = plural(abs(days), "día laborable", "días laborables")
    return f"{amount} {'más tarde' if days > 0 else 'antes'}"


def _end_text(result: PlanComparison) -> str | None:
    before, after = result.before.end, result.after.end
    if before is None or after is None or result.end_days is None:
        return None
    if before == after:
        return f"El fin planificado sigue siendo el {fmt.short_date(after)}."
    text = f"El fin planificado ha pasado del {fmt.short_date(before)} al {fmt.short_date(after)}"
    return f"{text}: {moved_text(result.end_days)}." if result.end_days else f"{text}."


def _tasks_text(result: PlanComparison) -> str:
    suffixes = [
        (ChangeKind.ADDED, "nueva", "nuevas"),
        (ChangeKind.REMOVED, "retirada", "retiradas"),
        (ChangeKind.DATES, "con otras fechas", "con otras fechas"),
        (ChangeKind.HOURS, "con otra estimación", "con otra estimación"),
        (ChangeKind.OWNER, "con otro responsable", "con otro responsable"),
    ]
    counts = [(n, one, many) for kind, one, many in suffixes if (n := result.count(kind))]
    if not counts:
        return "Ninguna tarea ha cambiado de alcance, fechas ni responsable."
    # «2 tareas nuevas, 1 con otras fechas»: el sustantivo solo hace falta una vez.
    first, *others = counts
    parts = [plural(first[0], f"tarea {first[1]}", f"tareas {first[2]}")]
    parts += [plural(*item) for item in others]
    text = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} y {parts[-1]}"
    return f"Hay {text}."


def _hours_text(result: PlanComparison) -> str | None:
    before, after = result.before.hours, result.after.hours
    if before is None or after is None or not before:
        return None
    if before == after:
        return f"El trabajo estimado sigue siendo de {fmt.quantity(after, 'hours')}."
    growth = fmt.signed(100 * (after - before) / before, "pct")
    causes = [
        (value, name)
        for value, name in (
            (result.hours_added, "tareas nuevas"),
            (-result.hours_removed, "tareas retiradas"),
            (result.hours_revised, "estimaciones revisadas"),
        )
        if value
    ]
    if len(causes) == 1:
        detail = f", por {causes[0][1]}"
    else:
        detail = ": " + ", ".join(f"{fmt.signed(v, 'hours')} de {name}" for v, name in causes)
    return (
        f"El trabajo estimado ha pasado de {fmt.quantity(before, 'hours')} a "
        f"{fmt.quantity(after, 'hours')} ({growth}){detail}."
    )


def _budget_text(result: PlanComparison, currency: str) -> str | None:
    before, after = (sum(getattr(b, side) for b in result.budget) for side in ("before", "after"))
    if not before or round(before) == round(after):
        return None
    growth = fmt.signed(100 * (after - before) / before, "pct")
    return (
        f"El presupuesto ha pasado de {fmt.money(before, currency)} a "
        f"{fmt.money(after, currency)} ({growth})."
    )


def summarize(result: PlanComparison, currency: str) -> tuple[str, ...]:
    """Lo que ha cambiado, en frases que se pueden leer solas."""
    texts = (
        _end_text(result),
        _tasks_text(result),
        _hours_text(result),
        _budget_text(result, currency),
    )
    return tuple(t for t in texts if t)
