"""Lo que tiene pendiente una persona, en qué orden y por qué.

El orden sale de reglas sobre los datos (vencimientos, quién espera, ruta crítica) y
cada sugerencia dice su motivo. No es una valoración de nadie: solo ordena trabajo.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from app import formatting as fmt
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.grading import plural
from app.intelligence.rag.search import normalize
from app.schemas.domain import Level, RegisterKind, TaskRow, TaskStatus

_SOON = 3
_MAX_FOCUS = 3


class WorkGroup(StrEnum):
    OVERDUE = "overdue"
    TODAY = "today"
    WEEK = "week"
    LATER = "later"
    # No depende de quien la tiene: espera a otra tarea o a que alguien la desbloquee.
    WAITING = "waiting"
    UNDATED = "undated"


@dataclass(frozen=True, slots=True)
class WorkItem:
    kind: str
    key: str
    title: str
    status: str
    group: WorkGroup
    due: dt.date | None
    start: dt.date | None = None
    # Fin previsto por el plan, que puede no ser el planificado.
    expected: dt.date | None = None
    priority: Level | None = None
    progress_pct: float | None = None
    critical: bool = False
    milestone: bool = False
    blocked_reason: str | None = None
    # Lo que falta por terminar antes de poder empezar.
    waiting_for: tuple[str, ...] = ()
    # Tareas abiertas que esperan por esta.
    holding: int = 0
    score: float = 0.0
    why: str | None = None


@dataclass(frozen=True, slots=True)
class DoneItem:
    key: str
    title: str
    on: dt.date


def is_person(name: str | None, person: str) -> bool:
    return bool(name) and normalize(name or "").split() == normalize(person).split()


def _dated(due: dt.date | None, today: dt.date) -> WorkGroup:
    if due is None:
        return WorkGroup.UNDATED
    if due < today:
        return WorkGroup.OVERDUE
    if due == today:
        return WorkGroup.TODAY
    sunday = today + dt.timedelta(days=6 - today.weekday())
    return WorkGroup.WEEK if due <= sunday else WorkGroup.LATER


def _reasons(
    due: dt.date | None, today: dt.date, holding: int = 0, critical: bool = False
) -> str | None:
    """Por qué conviene ir a ello, con los datos que lo dicen."""
    parts = []
    if due is not None and due < today:
        parts.append(f"venció hace {plural((today - due).days, 'día', 'días')}")
    elif due == today:
        parts.append("vence hoy")
    elif due is not None and (due - today).days <= _SOON:
        parts.append(f"vence el {fmt.weekday(due)}")
    if holding:
        parts.append(f"{plural(holding, 'tarea espera', 'tareas esperan')} por ella")
    if critical:
        parts.append("está en la ruta crítica")
    if not parts:
        return None
    text = " y ".join(parts[:2])
    return text[0].upper() + text[1:]


def _score(
    group: WorkGroup,
    due: dt.date | None,
    today: dt.date,
    holding: int,
    critical: bool,
    priority: Level | None,
) -> float:
    if group in (WorkGroup.WAITING, WorkGroup.UNDATED):
        return 0.0
    score = 0.0
    if due is not None:
        days = (due - today).days
        score += 60 + min(-days, 30) if days < 0 else max(0, 50 - 8 * days)
    score += 12 * min(holding, 4) + (20 if critical else 0)
    return score + {Level.HIGH: 15, Level.MEDIUM: 5}.get(priority, 0) if priority else score


def _task(
    task: TaskRow, analysis: ProjectAnalysis, titles: Mapping[str, TaskRow], holding: int
) -> WorkItem:
    today = analysis.data.as_of
    planned = analysis.schedule.task(task.task_id)
    missing = tuple(titles[d].task for d in task.depends_on if d in titles and titles[d].is_open)
    group = _dated(task.planned_end, today)
    can_start = task.status is TaskStatus.IN_PROGRESS or not missing
    if task.status is TaskStatus.BLOCKED or not can_start:
        group = WorkGroup.WAITING
    elif group in (WorkGroup.WEEK, WorkGroup.LATER) and (
        task.status is TaskStatus.IN_PROGRESS or (task.planned_start or dt.date.max) <= today
    ):
        # Ya se puede hacer algo por ella, aunque venza más adelante.
        group = WorkGroup.TODAY
    critical = bool(planned and planned.critical)
    due = task.planned_end
    return WorkItem(
        kind="task",
        key=task.task_id,
        title=task.task,
        status=task.status.value,
        group=group,
        due=due,
        start=task.planned_start,
        expected=planned.finish if planned and not planned.supposed else None,
        priority=task.priority,
        progress_pct=planned.progress_pct if planned else task.progress_pct,
        critical=critical,
        milestone=task.milestone,
        blocked_reason=task.blocked_reason,
        waiting_for=missing if group is WorkGroup.WAITING else (),
        holding=holding,
        score=_score(group, due, today, holding, critical, task.priority),
        why=_reasons(due, today, holding, critical),
    )


def work_items(analysis: ProjectAnalysis, person: str) -> list[WorkItem]:
    """Tareas, riesgos y asuntos abiertos cuyo responsable es esta persona."""
    data, today = analysis.data, analysis.data.as_of
    tasks = {t.task_id: t for t in data.tasks}
    waiting: dict[str, int] = {}
    for task in data.tasks:
        if task.is_open:
            for key in task.depends_on:
                waiting[key] = waiting.get(key, 0) + 1
    items = [
        _task(t, analysis, tasks, waiting.get(t.task_id, 0))
        for t in data.tasks
        if t.is_open and is_person(t.owner, person)
    ]
    for risk in data.risks:
        if risk.is_open and is_person(risk.owner, person):
            group = _dated(risk.due_date, today)
            items.append(
                WorkItem(
                    kind="risk",
                    key=risk.risk_id,
                    title=risk.description,
                    status=risk.status.value,
                    group=group,
                    due=risk.due_date,
                    score=_score(group, risk.due_date, today, 0, False, None),
                    why=_reasons(risk.due_date, today),
                )
            )
    for entry in data.register or ():
        if entry.is_open and is_person(entry.owner, person):
            group = _dated(entry.due_date, today)
            # Una decisión sin tomar suele parar a más gente que una tarea.
            extra = 10 if entry.kind is RegisterKind.DECISION and entry.due_date else 0
            items.append(
                WorkItem(
                    kind=entry.kind.value.lower(),
                    key=entry.item_id,
                    title=entry.title,
                    status=entry.status.value,
                    group=group,
                    due=entry.due_date,
                    priority=entry.severity,
                    score=_score(group, entry.due_date, today, 0, False, entry.severity) + extra,
                    why=_reasons(entry.due_date, today),
                )
            )
    return items


def finished_items(analysis: ProjectAnalysis, person: str, since: dt.date) -> list[DoneItem]:
    return [
        DoneItem(t.task_id, t.task, t.actual_end)
        for t in analysis.data.tasks
        if t.status is TaskStatus.DONE
        and t.actual_end is not None
        and since <= t.actual_end <= analysis.data.as_of
        and is_person(t.owner, person)
    ]


def focus(items: Sequence[WorkItem]) -> list[WorkItem]:
    """Por dónde empezar: como mucho tres, y solo si hay un motivo que dar."""
    ready = [i for i in items if i.score > 0 and i.why and i.group is not WorkGroup.LATER]
    return sorted(ready, key=lambda i: (-i.score, i.due or dt.date.max, i.title))[:_MAX_FOCUS]
