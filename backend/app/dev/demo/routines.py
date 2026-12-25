"""Rutinas de la demostración, con el rastro que habrían dejado hasta hoy.

Lo que cuentan sale del propio plan: el día en que una tarea cumplió tres días
bloqueada es el día en que la rutina avisó.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.context import AppContext
from app.dev.demo.portfolio import CARMEN, DIEGO
from app.intelligence.grading import plural
from app.intelligence.routines import next_moment
from app.models import (
    AppUser,
    CommentTarget,
    NoticeKind,
    Project,
    Routine,
    RoutineRun,
    RunStatus,
    utcnow,
)
from app.reports.templates import report_templates
from app.schemas.domain import RegisterKind, RegisterStatus, TaskStatus
from app.schemas.routines import CalendarTrigger
from app.services.inbox import Notice, audience, item_link, notify, project_leads
from app.services.routines import read_trigger, routine_templates
from app.services.workspace import WorkspaceSettings

_STUCK_AFTER = 3
# Cuántas veces atrás se cuenta una rutina de calendario.
_PAST = 3


def _utc(day: dt.date, at: str, zone: ZoneInfo) -> dt.datetime:
    hour, minute = (int(p) for p in at.split(":"))
    return dt.datetime.combine(day, dt.time(hour, minute), zone).astimezone(dt.UTC)


class _Builder:
    def __init__(self, context: AppContext, tenant_id: uuid.UUID, today: dt.date) -> None:
        self.zone = ZoneInfo(context.settings.timezone)
        self.tenant_id, self.today = tenant_id, today
        self.now = utcnow()
        self.templates = {t.key: t for t in routine_templates()}

    def routine(
        self, template: str, owner: AppUser, project: Project | None = None, **fields: Any
    ) -> Routine:
        chosen = self.templates[template]
        trigger = chosen.trigger
        if isinstance(trigger, CalendarTrigger):
            calendar = WorkspaceSettings().calendar()
            following = next_moment(trigger, self.now, self.zone, calendar)
        else:
            following = self.now + dt.timedelta(hours=1)
        return Routine(
            id=uuid.uuid4(),
            tenant_id=self.tenant_id,
            owner_id=owner.id,
            project_id=project.id if project else None,
            name=chosen.name,
            trigger=trigger.model_dump(mode="json"),
            action=chosen.action.model_dump(mode="json"),
            next_run_at=following,
            created_at=_utc(self.today - dt.timedelta(days=40), "09:00", self.zone),
            **{"seen": [], "is_enabled": True, **fields},
        )

    def run(self, routine: Routine, day: dt.date, at: str, text: str, link: str | None) -> Any:
        moment = min(_utc(day, at, self.zone), self.now)
        routine.last_run_at = max(routine.last_run_at or moment, moment)
        return RoutineRun(
            tenant_id=self.tenant_id,
            routine_id=routine.id,
            status=RunStatus.DONE,
            summary=text,
            link=link,
            created_at=moment,
        )

    def weekly(self, routine: Routine, text: str) -> list[Any]:
        """Las últimas veces que le ha tocado."""
        trigger = read_trigger(routine.trigger)
        assert isinstance(trigger, CalendarTrigger)
        last = self.today - dt.timedelta(days=(self.today.weekday() - trigger.weekday) % 7)
        days = [last - dt.timedelta(days=7 * back) for back in range(_PAST + 1)]
        past = [d for d in days if _utc(d, trigger.at, self.zone) <= self.now]
        return [self.run(routine, d, trigger.at, text, None) for d in past[:_PAST]]


async def add_routines(
    context: AppContext,
    db: AsyncSession,
    projects: Mapping[str, Project],
    people: Mapping[str, AppUser],
    children: Mapping[str, Mapping[str, Sequence[Mapping[str, Any]]]],
    today: dt.date,
) -> None:
    portal, cloud = projects["PORTAL"], projects["NUBE"]
    build = _Builder(context, portal.tenant_id, today)
    visitor = people[CARMEN]
    rows: list[Any] = []

    weekly = build.routine("weekly_report", visitor, portal)
    count = plural(len(await audience(db, portal)), "persona", "personas")
    title = report_templates()["weekly"].title_for(portal.name)
    told = f"Informe «{title}» creado. Aviso a {count}."
    rows += [weekly, *build.weekly(weekly, told)]

    stuck, late = build.routine("stuck_tasks", visitor), build.routine("late_decisions", visitor)
    rows += [stuck, late]
    for code, project in projects.items():
        leads = await project_leads(db, project)
        for task in children[code]["tasks"]:
            since = task["blocked_since"]
            if task["status"] is not TaskStatus.BLOCKED or since is None:
                continue
            day = since + dt.timedelta(days=_STUCK_AFTER)
            if day > today:
                continue
            stuck.seen = [*stuck.seen, f"{project.id}:blocked:{task['key']}:{since}"]
            link = item_link(project.id, CommentTarget.TASK, task["key"])
            title = f"«{task['title']}» lleva {_STUCK_AFTER} días bloqueada"
            text = f"Aviso a {plural(len(leads), 'persona', 'personas')}: {title} ({code})."
            run = build.run(stuck, day, "07:12", text, link)
            rows.append(run)
            await notify(
                db,
                project.tenant_id,
                leads,
                Notice(
                    kind=NoticeKind.ROUTINE,
                    title=title,
                    body=f"{project.name} · Rutina «{stuck.name}»",
                    link=link,
                    project_id=project.id,
                    is_priority=True,
                    group=f"routine:{stuck.id}:{task['key']}",
                    at=run.created_at,
                ),
            )
        for item in children[code]["register"]:
            due = item["due_date"]
            is_open = item["status"] not in (RegisterStatus.RESOLVED, RegisterStatus.REJECTED)
            if item["kind"] is RegisterKind.DECISION and is_open and due and due < today:
                late.seen = [*late.seen, f"{project.id}:undecided:{item['key']}:{due}"]
                link = item_link(project.id, CommentTarget.REGISTER, item["key"])
                text = f"Aviso a 1 persona: «{item['title']}» ({code}) debía estar tomada ayer."
                rows.append(build.run(late, due + dt.timedelta(days=1), "07:12", text, link))

    # Una de otra persona, sobre un proyecto compartido, y otra en pausa.
    progress = build.routine("update_progress", people[DIEGO], cloud)
    count = plural(len(await audience(db, cloud)), "persona", "personas")
    rows += [progress, *build.weekly(progress, f"Aviso enviado a {count}.")]
    rows.append(build.routine("schedule_slipping", visitor, is_enabled=False))
    db.add_all(rows)
