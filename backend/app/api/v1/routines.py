"""Rutinas: crearlas, probarlas y ver qué han hecho."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence

from fastapi import APIRouter, status
from sqlalchemy import func, select

from app.api.v1.common import ApiModel, Message
from app.auth.deps import CurrentUser, Principal
from app.authz.projects import require_project
from app.context import Ctx, Db
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.routines import describe_action, describe_trigger
from app.models import AppUser, Project, Routine, RoutineRun
from app.reports.templates import report_templates
from app.schemas.inputs import Input
from app.schemas.routines import Action, RoutineIn, Trigger
from app.services.kpis import workspace_kpis
from app.services.routine_runs import run_routine
from app.services.routines import (
    change_routine,
    create_routine,
    list_routines,
    read_action,
    read_trigger,
    record,
    require_routine,
    routine_templates,
    switch_routine,
)
from app.services.workspace import WorkspaceSettings

router = APIRouter(prefix="/routines", tags=["routines"])

_MAX_RUNS = 50


class RunOut(ApiModel):
    id: uuid.UUID
    status: str
    summary: str
    link: str | None
    created_at: dt.datetime


class RoutineProject(ApiModel):
    id: uuid.UUID
    code: str
    name: str


class RoutineOut(ApiModel):
    id: uuid.UUID
    name: str
    project: RoutineProject | None
    trigger: Trigger
    action: Action
    # Lo mismo en palabras: «Cada lunes a las 08:00» y «te avisa».
    when: str
    then: str
    is_enabled: bool
    next_run_at: dt.datetime | None
    last_run_at: dt.datetime | None
    last_run: RunOut | None
    owner: str
    is_mine: bool
    # Quien administra puede pausar o borrar las de otros, pero no cambiarlas.
    can_manage: bool


class RoutineTemplateOut(ApiModel):
    key: str
    name: str
    description: str
    needs_project: bool
    trigger: Trigger
    action: Action
    when: str
    then: str


class SwitchIn(Input):
    is_enabled: bool


def _words(
    trigger: Trigger, action: Action, kpis: Mapping[str, Kpi], currency: str
) -> dict[str, str]:
    names = {t.key: t.name for t in report_templates().values()}
    return {
        "when": describe_trigger(trigger, kpis, currency),
        "then": describe_action(action, names),
    }


async def _present(db: Db, principal: Principal, routines: Sequence[Routine]) -> list[RoutineOut]:
    kpis = await workspace_kpis(db, principal.tenant.id)
    fallback = WorkspaceSettings.of(principal.tenant).currency
    ids = [r.id for r in routines]
    projects = {
        p.id: p
        for p in await db.scalars(
            select(Project).where(Project.id.in_({r.project_id for r in routines if r.project_id}))
        )
    }
    owners = {
        u.id: u.name
        for u in await db.scalars(
            select(AppUser).where(AppUser.id.in_({r.owner_id for r in routines}))
        )
    }
    order = func.row_number().over(
        partition_by=RoutineRun.routine_id,
        order_by=(RoutineRun.created_at.desc(), RoutineRun.id),
    )
    recent = (
        select(RoutineRun.id, order.label("position"))
        .where(RoutineRun.routine_id.in_(ids))
        .subquery()
    )
    last = {
        run.routine_id: run
        for run in await db.scalars(
            select(RoutineRun).where(
                RoutineRun.id.in_(select(recent.c.id).where(recent.c.position == 1))
            )
        )
    }
    result = []
    for routine in routines:
        trigger, action = read_trigger(routine.trigger), read_action(routine.action)
        project = projects.get(routine.project_id) if routine.project_id else None
        run = last.get(routine.id)
        is_mine = routine.owner_id == principal.user.id
        result.append(
            RoutineOut(
                id=routine.id,
                name=routine.name,
                project=RoutineProject.model_validate(project) if project else None,
                trigger=trigger,
                action=action,
                **_words(trigger, action, kpis, project.currency if project else fallback),
                is_enabled=routine.is_enabled,
                next_run_at=routine.next_run_at if routine.is_enabled else None,
                last_run_at=routine.last_run_at,
                last_run=RunOut.model_validate(run) if run else None,
                owner=owners[routine.owner_id],
                is_mine=is_mine,
                can_manage=is_mine or principal.is_admin,
            )
        )
    return result


@router.get("")
async def get_routines(
    principal: CurrentUser, db: Db, project_id: uuid.UUID | None = None
) -> list[RoutineOut]:
    routines = await list_routines(db, principal)
    if project_id is not None:
        await require_project(db, principal, project_id)
        # Las que miran toda la cartera también actúan sobre este proyecto.
        routines = [r for r in routines if r.project_id in (None, project_id)]
    return await _present(db, principal, routines)


@router.get("/templates")
async def get_templates(principal: CurrentUser, db: Db) -> list[RoutineTemplateOut]:
    kpis = await workspace_kpis(db, principal.tenant.id)
    currency = WorkspaceSettings.of(principal.tenant).currency
    return [
        RoutineTemplateOut(
            key=t.key,
            name=t.name,
            description=t.description,
            needs_project=t.needs_project,
            trigger=t.trigger,
            action=t.action,
            **_words(t.trigger, t.action, kpis, currency),
        )
        for t in routine_templates()
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_routine(body: RoutineIn, principal: CurrentUser, context: Ctx, db: Db) -> RoutineOut:
    routine = await create_routine(context, db, principal, body)
    await db.commit()
    return (await _present(db, principal, [routine]))[0]


@router.put("/{routine_id}")
async def replace_routine(
    routine_id: uuid.UUID, body: RoutineIn, principal: CurrentUser, context: Ctx, db: Db
) -> RoutineOut:
    routine = await require_routine(db, principal, routine_id, change=True)
    await change_routine(context, db, principal, routine, body)
    await db.commit()
    return (await _present(db, principal, [routine]))[0]


@router.patch("/{routine_id}")
async def pause_routine(
    routine_id: uuid.UUID, body: SwitchIn, principal: CurrentUser, context: Ctx, db: Db
) -> RoutineOut:
    routine = await require_routine(db, principal, routine_id, manage=True)
    switch_routine(context, db, principal, routine, body.is_enabled)
    await db.commit()
    return (await _present(db, principal, [routine]))[0]


@router.delete("/{routine_id}")
async def delete_routine(routine_id: uuid.UUID, principal: CurrentUser, db: Db) -> Message:
    routine = await require_routine(db, principal, routine_id, manage=True)
    record(db, principal, routine, "deleted")
    await db.delete(routine)
    await db.commit()
    return Message(detail="Rutina borrada.")


@router.post("/{routine_id}/run")
async def run_now(routine_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db) -> RunOut:
    """La ejecuta ya, con todo lo que cumple la condición aunque ya se hubiera avisado."""
    routine = await require_routine(db, principal, routine_id, change=True)
    context.routine_limiter.check(f"routine:{principal.user.id}")
    run = await run_routine(context, routine.id, is_manual=True)
    assert run is not None
    return RunOut.model_validate(run)


@router.get("/{routine_id}/runs")
async def get_runs(routine_id: uuid.UUID, principal: CurrentUser, db: Db) -> list[RunOut]:
    routine = await require_routine(db, principal, routine_id)
    rows = await db.scalars(
        select(RoutineRun)
        .where(RoutineRun.routine_id == routine.id)
        .order_by(RoutineRun.created_at.desc(), RoutineRun.id)
        .limit(_MAX_RUNS)
    )
    return [RunOut.model_validate(r) for r in rows]
