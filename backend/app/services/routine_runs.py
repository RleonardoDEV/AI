"""Ejecución de las rutinas: qué toca, qué cumple su condición y qué se hace.

Actúan con los permisos de quien las creó, comprobados cada vez: si pierde el acceso a
un proyecto, su rutina se pausa. No usan ningún modelo, y cada ejecución deja dicho qué
pasó.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.authz.projects import can_edit, list_projects, require_project
from app.context import AppContext
from app.errors import AppError, ForbiddenError
from app.intelligence.grading import plural
from app.intelligence.routines import Match, find_matches, summary_of
from app.models import (
    AppUser,
    CommentTarget,
    NoticeKind,
    Project,
    ProjectStatus,
    Routine,
    RoutineRun,
    RunStatus,
    Tenant,
    utcnow,
)
from app.schemas.inputs import ReportIn, TaskIn
from app.schemas.routines import (
    Action,
    CalendarTrigger,
    NotifyAction,
    ReportAction,
    TaskAction,
    Trigger,
)
from app.services import audit
from app.services.inbox import (
    Notice,
    accounts_of,
    audience,
    cut,
    flush_notices,
    item_link,
    notify,
    project_leads,
)
from app.services.items import create_task
from app.services.kpis import workspace_kpis
from app.services.mutations import commit_change
from app.services.projects import analyze_projects
from app.services.reports import create_report
from app.services.routines import first_run, is_private, read_action, read_trigger
from app.services.workspace import WorkspaceSettings

_TICK_SECONDS = 60.0
# Cada cuánto se miran las condiciones. Se miden en días: más a menudo no aporta nada.
_CHECK_EVERY = dt.timedelta(hours=1)
_MAX_FAILURES = 5
_MAX_LISTED = 6
_BATCH = 200

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Found:
    """Lo que cumple la condición: lo nuevo y lo que ya se había avisado."""

    new: tuple[tuple[Project, Match], ...] = ()
    known: tuple[tuple[Project, Match], ...] = ()

    @property
    def identities(self) -> list[str]:
        return sorted(f"{p.id}:{m.identity}" for p, m in (*self.new, *self.known))


@dataclass(frozen=True, slots=True)
class Outcome:
    status: RunStatus
    summary: str
    link: str | None = None
    # Sin valor, no cambia lo que ya se avisó.
    seen: list[str] | None = None
    pause: bool = False


@dataclass(frozen=True, slots=True)
class _Job:
    context: AppContext
    db: AsyncSession
    principal: Principal
    routine: Routine
    trigger: Trigger
    action: Action
    projects: tuple[Project, ...]
    found: Found = field(default_factory=Found)


async def _projects(db: AsyncSession, principal: Principal, routine: Routine) -> list[Project]:
    """Proyectos abiertos sobre los que puede actuar hoy quien la creó."""
    private = is_private(read_action(routine.action))
    if routine.project_id is not None:
        chosen = [await require_project(db, principal, routine.project_id, write=not private)]
    else:
        chosen = list(await list_projects(db, principal))
        if not private:
            chosen = [p for p in chosen if await can_edit(db, principal, p.id)]
    return [p for p in chosen if p.archived_at is None and p.status != ProjectStatus.CLOSED]


async def _look(job: _Job, *, everything: bool) -> Found:
    trigger = job.trigger
    if isinstance(trigger, CalendarTrigger):
        return Found()
    tenant = job.principal.tenant
    analyses = await analyze_projects(job.context, job.db, tenant, job.projects)
    kpis = await workspace_kpis(job.db, tenant.id)
    known = set() if everything else set(job.routine.seen)
    groups: tuple[list[tuple[Project, Match]], list[tuple[Project, Match]]] = ([], [])
    for project in job.projects:
        for match in find_matches(trigger, analyses[project.id], kpis, project.currency):
            groups[f"{project.id}:{match.identity}" in known].append((project, match))
    return Found(tuple(groups[False]), tuple(groups[True]))


def _listed(pairs: Sequence[tuple[Project, Match]], *, with_project: bool) -> str:
    texts = []
    for project, match in pairs[:_MAX_LISTED]:
        place = f" ({project.code})" if with_project and match.target != "project" else ""
        name = match.title if match.target == "project" else f"«{match.title}»"
        texts.append(f"{name}{place} {match.detail}")
    more = len(pairs) - _MAX_LISTED
    return "; ".join(texts) + (f" y {more} más" if more > 0 else "")


def _link(pairs: Sequence[tuple[Project, Match]], *, is_own: bool = False) -> str:
    """`is_own`: todo es de quien lo recibe, así que lo encontrará en «Mi trabajo»."""
    places = {(p.id, m.target) for p, m in pairs}
    if len(places) > 1:
        return "/work" if is_own else "/"
    project, match = pairs[0]
    if match.target == "project":
        return f"/projects/{project.id}"
    target = CommentTarget.TASK if match.target == "task" else CommentTarget.REGISTER
    return (
        item_link(project.id, target, match.key)
        if len(pairs) == 1
        else (f"/projects/{project.id}/{'plan' if match.target == 'task' else 'register'}")
    )


async def _recipients(job: _Job, to: str, project: Project | None) -> set[uuid.UUID]:
    if to == "me" or project is None:
        return {job.principal.user.id}
    if to == "lead":
        return await project_leads(job.db, project)
    return {u.id for u in await audience(job.db, project)}


async def _tell(
    job: _Job, people: Iterable[uuid.UUID], title: str, body: str, link: str, *, urgent: bool
) -> int:
    chosen = set(people)
    owner, routine = job.principal.user, job.routine
    own = f"Rutina «{routine.name}»"
    for user_id in chosen:
        source = own if user_id == owner.id else f"{own} de {owner.name}"
        await notify(
            job.db,
            routine.tenant_id,
            [user_id],
            Notice(
                kind=NoticeKind.ROUTINE,
                title=title,
                body=f"{body} · {source}" if body else source,
                link=link,
                project_id=routine.project_id,
                actor=None if user_id == owner.id else owner.name,
                is_priority=urgent,
                group=f"routine:{routine.id}",
            ),
        )
    return len(chosen)


async def _assign(job: _Job, to: str) -> dict[uuid.UUID, Found]:
    """Qué le toca a cada persona: quien dirige o es responsable solo recibe lo suyo."""
    shares: dict[uuid.UUID, tuple[list[Any], list[Any]]] = defaultdict(lambda: ([], []))
    people = {p.id: await audience(job.db, p) for p in job.projects} if to == "owner" else {}
    leads: dict[uuid.UUID, set[uuid.UUID]] = {}
    for is_known, pairs in enumerate((job.found.new, job.found.known)):
        for project, match in pairs:
            if to == "owner":
                owner = match.owner or ""
                chosen = accounts_of(people[project.id], [owner])[owner]
            else:
                if project.id not in leads:
                    leads[project.id] = await _recipients(job, to, project)
                chosen = leads[project.id]
            for user_id in chosen:
                shares[user_id][is_known].append((project, match))
    return {u: Found(tuple(new), tuple(known)) for u, (new, known) in shares.items() if new}


async def _notify(job: _Job, action: NotifyAction) -> Outcome:
    trigger, project = job.trigger, job.projects[0] if job.routine.project_id else None
    if isinstance(trigger, CalendarTrigger):
        link = f"/projects/{project.id}" if project else "/work"
        people = await _recipients(job, action.to, project)
        body = project.name if project else ""
        told = await _tell(
            job, people, action.message or job.routine.name, body, link, urgent=action.to == "me"
        )
        return Outcome(RunStatus.DONE, f"Aviso enviado a {_people(action.to, told)}.", link)

    many = len(job.projects) > 1
    shares = await _assign(job, action.to)
    for user_id, mine in shares.items():
        title = summary_of(trigger, [m for _, m in mine.new])
        parts = [] if len(mine.new) == 1 else [_listed(mine.new, with_project=many)]
        if len(mine.new) == 1 and mine.new[0][1].target != "project":
            parts.append(mine.new[0][0].name)
        if mine.known:
            parts.append(f"Siguen igual: {_listed(mine.known, with_project=many)}")
        if action.message:
            parts.insert(0, action.message)
        link = _link(mine.new, is_own=action.to == "owner")
        await _tell(job, [user_id], title, ". ".join(parts), link, urgent=True)
    what = _listed(job.found.new, with_project=many)
    if not shares:
        # Un responsable que es un nombre sin cuenta no puede recibir nada.
        return Outcome(RunStatus.IDLE, f"{what}. Nadie de los responsables tiene cuenta.")
    whom = _people(action.to, len(shares))
    return Outcome(RunStatus.DONE, f"Aviso a {whom}: {what}.", _link(job.found.new))


def _people(to: str, count: int) -> str:
    return "ti" if to == "me" else plural(count, "persona", "personas")


async def _report(job: _Job, action: ReportAction) -> Outcome:
    project = job.projects[0] if job.routine.project_id else None
    body = ReportIn(template=action.template, project_ids=[project.id] if project else [])
    report = await create_report(job.context, job.db, job.principal, body)
    await job.db.flush()
    audit.record(
        job.db,
        tenant_id=job.routine.tenant_id,
        user_id=job.principal.user.id,
        action="report.created",
        project_id=report.project_id,
        template=report.template,
        routine_id=str(job.routine.id),
    )
    link = f"/reports/{report.id}"
    people = await _recipients(job, action.to, project)
    title = f"Informe listo: {report.title}"
    told = await _tell(job, people, title, _reason(job), link, urgent=False)
    summary = f"Informe «{report.title}» creado. Aviso a {_people(action.to, told)}."
    return Outcome(RunStatus.DONE, summary, link)


def _reason(job: _Job) -> str:
    """Por qué se hace ahora, si no es por calendario."""
    if isinstance(job.trigger, CalendarTrigger):
        return ""
    return _listed(job.found.new, with_project=len(job.projects) > 1)


async def _task(job: _Job, action: TaskAction) -> Outcome:
    project, today = job.projects[0], job.context.today()
    calendar = WorkspaceSettings.of(job.principal.tenant).calendar()
    start = calendar.on_or_after(today)
    body = TaskIn(
        title=action.title,
        owner=action.owner,
        planned_start=start,
        planned_end=calendar.shift(start, action.due_in),
        description=_reason(job) or None,
    )
    task = await create_task(job.db, job.principal, project, body, today)
    link = item_link(project.id, CommentTarget.TASK, task.key)
    await job.db.flush()
    await commit_change(
        job.context,
        job.db,
        job.principal,
        project,
        "task.created",
        key=task.key,
        routine_id=str(job.routine.id),
    )
    return Outcome(RunStatus.DONE, f"Tarea {task.key} «{task.title}» añadida al plan.", link)


async def _act(
    context: AppContext,
    db: AsyncSession,
    principal: Principal,
    routine: Routine,
    *,
    is_manual: bool,
) -> Outcome:
    try:
        projects = await _projects(db, principal, routine)
    except ForbiddenError as error:
        return Outcome(RunStatus.FAILED, error.message, pause=True)
    trigger, action = read_trigger(routine.trigger), read_action(routine.action)
    if not is_private(action) and not principal.can_write:
        message = "Quien la creó ya solo tiene permiso de lectura."
        return Outcome(RunStatus.FAILED, message, pause=True)
    if not projects and not (isinstance(trigger, CalendarTrigger) and is_private(action)):
        text = (
            "El proyecto está cerrado o archivado."
            if routine.project_id
            else ("No hay proyectos abiertos.")
        )
        return Outcome(RunStatus.IDLE, text)
    job = _Job(context, db, principal, routine, trigger, action, tuple(projects))
    job = replace(job, found=await _look(job, everything=is_manual))
    seen = job.found.identities
    if not isinstance(trigger, CalendarTrigger) and not job.found.new:
        return Outcome(RunStatus.IDLE, "Nada cumple la condición ahora mismo.", seen=seen)
    match action:
        case NotifyAction():
            done = await _notify(job, action)
        case ReportAction():
            done = await _report(job, action)
        case TaskAction():
            done = await _task(job, action)
    return replace(done, seen=seen)


async def _owner(db: AsyncSession, routine: Routine) -> Principal | None:
    row = (
        await db.execute(
            select(AppUser, Tenant)
            .join(Tenant, Tenant.id == AppUser.tenant_id)
            .where(AppUser.id == routine.owner_id, AppUser.is_active.is_(True))
        )
    ).one_or_none()
    return Principal(user=row[0], tenant=row[1], session_id=routine.id) if row else None


async def run_routine(
    context: AppContext, routine_id: uuid.UUID, *, is_manual: bool = False
) -> RoutineRun | None:
    """La ejecuta y deja constancia. None si solo ha mirado y no había nada que contar."""
    async with context.db.sessions() as db:
        routine = await db.get(Routine, routine_id)
        if routine is None:
            return None
        principal = await _owner(db, routine)
        if principal is None:
            routine.is_enabled = False
            await db.commit()
            return None
        try:
            outcome = await _act(context, db, principal, routine, is_manual=is_manual)
        except Exception as error:
            # Lo que quedó a medias se deshace; lo que se cuenta va en su propia transacción.
            await db.rollback()
            if isinstance(error, AppError):
                outcome = Outcome(RunStatus.FAILED, error.message)
            else:
                log.exception("routine.failed", routine_id=str(routine_id))
                outcome = Outcome(RunStatus.FAILED, "Ha fallado por un error interno.")
            routine = await db.get_one(Routine, routine_id)
        return await _finish(context, db, routine, outcome, is_manual=is_manual)


async def _finish(
    context: AppContext,
    db: AsyncSession,
    routine: Routine,
    outcome: Outcome,
    *,
    is_manual: bool,
) -> RoutineRun | None:
    now = utcnow()
    routine.last_run_at = now
    if outcome.seen is not None:
        routine.seen = outcome.seen
    is_check = not isinstance(read_trigger(routine.trigger), CalendarTrigger)
    run = None
    if is_manual or not is_check or outcome.status is not RunStatus.IDLE:
        run = RoutineRun(
            tenant_id=routine.tenant_id,
            routine_id=routine.id,
            status=outcome.status,
            summary=cut(outcome.summary, 400),
            link=outcome.link,
            created_at=now,
        )
        db.add(run)
        await db.flush()
    if outcome.status is RunStatus.FAILED and routine.is_enabled:
        recent = await db.scalars(
            select(RoutineRun.status)
            .where(RoutineRun.routine_id == routine.id)
            .order_by(RoutineRun.created_at.desc(), RoutineRun.id)
            .limit(_MAX_FAILURES)
        )
        in_a_row = recent.all()
        exhausted = len(in_a_row) == _MAX_FAILURES and set(in_a_row) == {RunStatus.FAILED}
        if outcome.pause or exhausted:
            routine.is_enabled = False
            await notify(
                db,
                routine.tenant_id,
                [routine.owner_id],
                Notice(
                    kind=NoticeKind.ROUTINE,
                    title=f"La rutina «{routine.name}» se ha pausado",
                    body=outcome.summary,
                    link="/routines",
                    is_priority=True,
                ),
            )
    await db.commit()
    flush_notices(context, db, routine.tenant_id)
    return run


async def claim(context: AppContext, routine: Routine, following: dt.datetime) -> bool:
    """La reserva antes de hacerla: con dos servidores, solo uno la ejecuta."""
    async with context.db.sessions() as db:
        claimed: CursorResult[Any] = await db.execute(  # type: ignore[assignment]
            update(Routine)
            .where(Routine.id == routine.id, Routine.next_run_at == routine.next_run_at)
            .values(next_run_at=following)
        )
        await db.commit()
    return claimed.rowcount == 1


async def run_due_routines(context: AppContext, now: dt.datetime | None = None) -> int:
    """Ejecuta lo que toca. Lo que se perdió con el servidor parado se hace una vez, no varias."""
    moment = now or utcnow()
    async with context.db.sessions() as db:
        due = (
            await db.execute(
                select(Routine, Tenant)
                .join(Tenant, Tenant.id == Routine.tenant_id)
                .where(Routine.is_enabled.is_(True), Routine.next_run_at <= moment)
                .order_by(Routine.next_run_at)
                .limit(_BATCH)
            )
        ).all()
    done = 0
    for routine, tenant in due:
        trigger = read_trigger(routine.trigger)
        following = (
            first_run(context, tenant, trigger, moment)
            if isinstance(trigger, CalendarTrigger)
            else moment + _CHECK_EVERY
        )
        if await claim(context, routine, following):
            await run_routine(context, routine.id)
            done += 1
    return done


async def routine_loop(context: AppContext) -> None:
    while True:
        try:
            await run_due_routines(context)
        except Exception:
            log.exception("routines.failed")
        await asyncio.sleep(_TICK_SECONDS)
