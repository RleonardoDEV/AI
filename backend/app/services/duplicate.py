"""Un proyecto como plantilla de otro: el mismo plan, en otras fechas y sin empezar."""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Mapping, Sequence
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import InvalidError
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.compare import workdays_between
from app.models import BudgetEntry, Project, Resource, Risk, Task
from app.schemas.domain import RiskStatus, TaskStatus


class Part(StrEnum):
    """Lo que se copia además del plan."""

    TEAM = "team"
    RISKS = "risks"
    BUDGET = "budget"


class Mover:
    """Lleva fechas de un plan a otro conservando los días laborables entre ellas."""

    def __init__(self, calendar: WorkCalendar, origin: dt.date, start: dt.date) -> None:
        self.calendar = calendar
        self.workdays = workdays_between(
            calendar, calendar.on_or_after(origin), calendar.on_or_after(start)
        )

    def day(self, day: dt.date) -> dt.date:
        return self.calendar.shift(self.calendar.on_or_after(day), self.workdays)

    def window(
        self, start: dt.date | None, end: dt.date | None
    ) -> tuple[dt.date | None, dt.date | None]:
        if start is None or end is None:
            return self.day(start) if start else None, self.day(end) if end else None
        first = self.day(start)
        length = max(1, self.calendar.count(start, end))
        return first, self.calendar.shift(first, length - 1)


def plan_origin(project: Project, tasks: Sequence[Task]) -> dt.date | None:
    """Primer día del plan: el que pasará a ser el inicio de la copia."""
    days = [d for t in tasks if (d := t.planned_start or t.planned_end)]
    return min(days, default=project.start_date)


async def plan_of(db: AsyncSession, project: Project) -> Sequence[Task]:
    rows = await db.scalars(
        select(Task)
        .where(Task.project_id == project.id, Task.status != TaskStatus.CANCELLED)
        .order_by(Task.position, Task.key)
    )
    tasks = rows.all()
    if not tasks:
        raise InvalidError("El proyecto no tiene tareas: no hay plan que copiar.")
    return tasks


def _copy_tasks(copy: Project, tasks: Sequence[Task], mover: Mover, *, owners: bool) -> list[Task]:
    keys = {t.key for t in tasks}
    result = []
    for task in tasks:
        start, end = mover.window(task.planned_start, task.planned_end)
        result.append(
            Task(
                tenant_id=copy.tenant_id,
                project_id=copy.id,
                key=task.key,
                title=task.title,
                description=task.description,
                phase=task.phase,
                owner=task.owner if owners else None,
                status=TaskStatus.NOT_STARTED,
                priority=task.priority,
                planned_start=start,
                planned_end=end,
                estimated_hours=task.estimated_hours,
                milestone=task.milestone,
                critical=task.critical,
                depends_on=[k for k in task.depends_on or () if k in keys],
                checklist=[{**c, "done": False} for c in task.checklist or ()],
                position=task.position,
            )
        )
    return result


async def copy_plan(
    db: AsyncSession,
    source: Project,
    copy: Project,
    tasks: Sequence[Task],
    mover: Mover,
    parts: Collection[Part],
    today: dt.date,
) -> None:
    """Añade a `copy` lo pedido de `source`. No confirma.

    Lo que ocurrió se queda en el original: avance, horas y gasto reales, ausencias,
    registro, documentos y comentarios.
    """
    owner = {"tenant_id": copy.tenant_id, "project_id": copy.id}
    db.add_all(_copy_tasks(copy, tasks, mover, owners=Part.TEAM in parts))
    if Part.TEAM in parts:
        people = await db.scalars(select(Resource).where(Resource.project_id == source.id))
        db.add_all(
            Resource(
                **owner,
                name=p.name,
                role=p.role,
                allocation_pct=p.allocation_pct,
                key_resource=p.key_resource,
            )
            for p in people
        )
    if Part.RISKS in parts:
        risks = await db.scalars(select(Risk).where(Risk.project_id == source.id))
        db.add_all(
            Risk(
                **owner,
                key=r.key,
                description=r.description,
                category=r.category,
                probability=r.probability,
                impact=r.impact,
                owner=r.owner if Part.TEAM in parts else None,
                status=RiskStatus.OPEN,
                mitigation=r.mitigation,
                identified_on=today,
            )
            for r in risks
        )
    if Part.BUDGET in parts:
        lines = await db.scalars(select(BudgetEntry).where(BudgetEntry.project_id == source.id))
        db.add_all(_copy_budget(owner, line, mover) for line in lines)


def _copy_budget(owner: Mapping[str, Any], line: BudgetEntry, mover: Mover) -> BudgetEntry:
    period, item = line.period, line.item
    moved = _move_month(period, mover)
    if period and moved:
        # «Personal · 03/2026» lleva el mes en el nombre.
        old, new = (f"{p[5:]}/{p[:4]}" for p in (period, moved))
        item = item.replace(old, new)
    return BudgetEntry(
        **owner,
        item=item,
        category=line.category,
        period=moved or period,
        planned_amount=line.planned_amount,
        planned_hours=line.planned_hours,
        currency=line.currency,
    )


def _move_month(period: str | None, mover: Mover) -> str | None:
    """«2026-03» desplazado. None si el periodo no es un mes."""
    try:
        middle = dt.date.fromisoformat(f"{period}-15")
    except ValueError:
        return None
    return f"{mover.day(middle):%Y-%m}"
