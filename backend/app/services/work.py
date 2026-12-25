"""Trabajo de una persona en todos sus proyectos y resumen del día para compartir."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app import formatting as fmt
from app.auth.deps import Principal
from app.authz.projects import list_projects
from app.context import AppContext
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.mywork import (
    DoneItem,
    WorkGroup,
    WorkItem,
    finished_items,
    focus,
    work_items,
)
from app.models import Project, ProjectStatus
from app.services.projects import analyze_projects
from app.services.workspace import WorkspaceSettings

_ORDER = {group: number for number, group in enumerate(WorkGroup)}
_MAX_LINES = 8


@dataclass(frozen=True, slots=True)
class PersonalWork:
    as_of: dt.date
    # Desde cuándo cuenta lo terminado: el último día laborable.
    since: dt.date
    items: tuple[tuple[Project, WorkItem], ...]
    done: tuple[tuple[Project, DoneItem], ...]
    focus: tuple[tuple[Project, WorkItem], ...]

    def standup(self) -> str:
        """Resumen del día en texto, listo para pegar en un chat o un correo."""
        doing = [
            (p, i)
            for p, i in self.items
            if i.kind == "task" and i.group in (WorkGroup.OVERDUE, WorkGroup.TODAY)
        ]
        waiting = [(p, i) for p, i in self.items if i.group is WorkGroup.WAITING and _is_stuck(i)]
        pending = [
            (p, i)
            for p, i in self.items
            if i.kind != "task" and i.group in (WorkGroup.OVERDUE, WorkGroup.TODAY)
        ]
        blocks = [
            (
                f"Hecho desde el {fmt.weekday(self.since)}",
                [f"{d.title} ({p.code})" for p, d in self.done],
            ),
            ("En marcha", [f"{i.title} ({p.code}){_note(i, self.as_of)}" for p, i in doing]),
            ("Parado", [f"{i.title} ({p.code}): {_cause(i)}" for p, i in waiting]),
            (
                "Por decidir o resolver",
                [f"{i.title} ({p.code}){_note(i, self.as_of)}" for p, i in pending],
            ),
        ]
        lines = [f"{fmt.weekday(self.as_of).capitalize()}, {fmt.long_date(self.as_of)}"]
        for title, entries in blocks:
            if entries:
                more = len(entries) - _MAX_LINES
                lines += ["", f"{title}:", *(f"- {e}" for e in entries[:_MAX_LINES])]
                if more > 0:
                    lines.append(f"- y {more} más")
        if len(lines) == 1:
            lines += ["", "Sin tareas en marcha ni nada parado."]
        return "\n".join(lines)


def _is_stuck(item: WorkItem) -> bool:
    return item.status == "BLOCKED"


def _cause(item: WorkItem) -> str:
    return item.blocked_reason or "bloqueada, sin motivo anotado"


def _note(item: WorkItem, today: dt.date) -> str:
    if item.due is None:
        return ""
    if item.due < today:
        return f", venció el {fmt.day_month(item.due)}"
    return ", vence hoy" if item.due == today else f", hasta el {fmt.day_month(item.due)}"


def gather_work(
    projects: Sequence[tuple[Project, ProjectAnalysis]], person: str, today: dt.date, since: dt.date
) -> PersonalWork:
    live = [(p, a) for p, a in projects if p.status != ProjectStatus.CLOSED]
    items = [(p, i) for p, analysis in live for i in work_items(analysis, person)]
    items.sort(
        key=lambda pair: (
            _ORDER[pair[1].group],
            pair[1].due or dt.date.max,
            -pair[1].score,
            pair[1].title,
        )
    )
    done = [(p, d) for p, analysis in live for d in finished_items(analysis, person, since)]
    chosen = {id(i) for i in focus([i for _, i in items])}
    first = sorted((pair for pair in items if id(pair[1]) in chosen), key=lambda x: -x[1].score)
    return PersonalWork(today, since, tuple(items), tuple(done), tuple(first))


async def personal_work(
    context: AppContext, db: AsyncSession, principal: Principal
) -> PersonalWork:
    projects = await list_projects(db, principal)
    analyses = await analyze_projects(context, db, principal.tenant, projects)
    today = context.today()
    # «Hecho desde» el último día laborable: el lunes cuenta también el viernes.
    since = WorkspaceSettings.of(principal.tenant).calendar().shift(today, -1)
    pairs = [(p, analyses[p.id]) for p in projects]
    return gather_work(pairs, principal.user.name, today, since)
