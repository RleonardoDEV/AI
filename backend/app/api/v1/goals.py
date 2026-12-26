"""Objetivos con resultados clave que se miden solos."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence

from fastapi import APIRouter, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.common import ApiModel, Message
from app.auth.deps import CurrentUser, Principal, Writer
from app.authz.access import DataAccess
from app.authz.projects import require_project
from app.context import AppContext, Ctx, Db
from app.intelligence.goals import GoalState, Measured, describe_result
from app.models import AppUser, Goal
from app.schemas.domain import ClaimType, HealthStatus
from app.schemas.goals import CheckIn, GoalIn, GoalPatch
from app.services.events import Event
from app.services.goals import (
    GoalView,
    can_change,
    change_goal,
    check_in,
    close_goal,
    create_goal,
    draft_goal,
    list_goals,
    record,
    reopen_goal,
    require_goal,
    view_goals,
)
from app.services.inbox import flush_notices

router = APIRouter(prefix="/goals", tags=["objetivos"])


class ReadingOut(ApiModel):
    on: dt.date
    value: float


class ResultOut(ApiModel):
    id: str
    name: str
    # Vacío = el valor lo anota alguien.
    kpi: str | None
    unit: str
    direction: str
    start: float | None
    target: float
    value: float | None
    progress: float | None
    expected: float
    status: HealthStatus
    claim: ClaimType
    is_met: bool
    # Ya se cumplía al empezar: se trata de mantenerlo.
    is_upkeep: bool
    # El resultado en una frase.
    text: str
    series: list[ReadingOut]

    @classmethod
    def of(cls, item: Measured, currency: str) -> ResultOut:
        result = item.result
        return cls(
            id=result.id,
            name=result.name,
            kpi=result.kpi,
            unit=result.unit,
            direction=item.direction,
            start=result.start,
            target=result.target,
            value=item.value,
            progress=item.progress,
            expected=item.expected,
            status=item.status,
            claim=item.claim,
            is_met=item.is_met,
            is_upkeep=item.is_upkeep,
            text=f"{describe_result(item, currency)}.",
            series=[ReadingOut.model_validate(p, from_attributes=True) for p in item.series],
        )


class GoalProject(ApiModel):
    id: uuid.UUID
    code: str
    name: str


class GoalOwner(ApiModel):
    id: uuid.UUID
    name: str


class PointOut(ApiModel):
    on: dt.date
    progress: float
    expected: float


class GoalOut(ApiModel):
    id: uuid.UUID
    name: str
    description: str | None
    owner: GoalOwner | None
    starts_on: dt.date
    ends_on: dt.date
    closed_at: dt.datetime | None
    # Vacío no es «ninguno»: con `is_portfolio` cuenta toda la cartera.
    projects: list[GoalProject]
    is_portfolio: bool
    state: GoalState
    status: HealthStatus
    progress: float | None
    expected: float
    summary: str
    currency: str
    results: list[ResultOut]
    # Avance semana a semana frente al que tocaba.
    points: list[PointOut]
    can_edit: bool
    version: int


async def _present(
    db: AsyncSession, principal: Principal, views: Sequence[GoalView]
) -> list[GoalOut]:
    access = await DataAccess.load(db, principal)
    ids = {v.goal.owner_id for v in views if v.goal.owner_id}
    rows = await db.execute(select(AppUser.id, AppUser.name).where(AppUser.id.in_(ids)))
    names = {row.id: row.name for row in rows}
    return [
        GoalOut(
            id=goal.id,
            name=goal.name,
            description=goal.description,
            owner=GoalOwner(id=goal.owner_id, name=names[goal.owner_id])
            if goal.owner_id in names and goal.owner_id
            else None,
            starts_on=goal.starts_on,
            ends_on=goal.ends_on,
            closed_at=goal.closed_at,
            projects=[] if not goal.scope else [GoalProject.model_validate(p) for p in v.projects],
            is_portfolio=not goal.scope,
            state=v.standing.state,
            status=v.standing.status,
            progress=v.standing.progress,
            expected=v.standing.expected,
            summary=v.summary,
            currency=v.currency,
            results=[ResultOut.of(r, v.currency) for r in v.standing.results],
            points=[PointOut.model_validate(p) for p in v.standing.points],
            can_edit=can_change(access, goal),
            version=goal.version,
        )
        for v in views
        for goal in (v.goal,)
    ]


async def _one(context: AppContext, db: AsyncSession, principal: Principal, goal: Goal) -> GoalOut:
    views = await view_goals(context, db, principal.tenant, [goal])
    return (await _present(db, principal, views))[0]


async def _save(context: AppContext, db: AsyncSession, principal: Principal, goal: Goal) -> GoalOut:
    await db.commit()
    flush_notices(context, db, principal.tenant.id)
    context.events.publish(principal.tenant.id, Event("goals"))
    return await _one(context, db, principal, goal)


@router.get("")
async def get_goals(
    principal: CurrentUser,
    context: Ctx,
    db: Db,
    project_id: uuid.UUID | None = None,
    closed: bool = False,
) -> list[GoalOut]:
    if project_id is not None:
        await require_project(db, principal, project_id)
    views = await list_goals(context, db, principal, project_id=project_id, include_closed=closed)
    return await _present(db, principal, views)


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_goal(body: GoalIn, principal: Writer, context: Ctx, db: Db) -> GoalOut:
    goal = await create_goal(context, db, principal, body)
    return await _save(context, db, principal, goal)


@router.post("/preview")
async def preview_goal(body: GoalIn, principal: CurrentUser, context: Ctx, db: Db) -> GoalOut:
    """Cómo quedaría: de qué valor parte cada resultado y cómo iría hoy. No guarda nada."""
    goal = await draft_goal(context, db, principal, body)
    return await _one(context, db, principal, goal)


@router.get("/{goal_id}")
async def get_goal(goal_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db) -> GoalOut:
    goal = await require_goal(db, await DataAccess.load(db, principal), goal_id)
    return await _one(context, db, principal, goal)


async def _editable(db: AsyncSession, principal: Principal, goal_id: uuid.UUID) -> Goal:
    return await require_goal(db, await DataAccess.load(db, principal), goal_id, write=True)


@router.patch("/{goal_id}")
async def edit_goal(
    goal_id: uuid.UUID, body: GoalPatch, principal: Writer, context: Ctx, db: Db
) -> GoalOut:
    goal = await _editable(db, principal, goal_id)
    await change_goal(context, db, principal, goal, body)
    return await _save(context, db, principal, goal)


@router.post("/{goal_id}/check-in")
async def add_reading(
    goal_id: uuid.UUID, body: CheckIn, principal: Writer, context: Ctx, db: Db
) -> GoalOut:
    """Anota el valor de los resultados que no tienen KPI."""
    goal = await _editable(db, principal, goal_id)
    check_in(db, principal, goal, body, context.today())
    return await _save(context, db, principal, goal)


@router.post("/{goal_id}/close")
async def finish_goal(goal_id: uuid.UUID, principal: Writer, context: Ctx, db: Db) -> GoalOut:
    """Lo da por terminado y fija sus valores."""
    goal = await _editable(db, principal, goal_id)
    await close_goal(context, db, principal, goal)
    return await _save(context, db, principal, goal)


@router.post("/{goal_id}/reopen")
async def restart_goal(goal_id: uuid.UUID, principal: Writer, context: Ctx, db: Db) -> GoalOut:
    goal = await _editable(db, principal, goal_id)
    reopen_goal(db, principal, goal)
    return await _save(context, db, principal, goal)


@router.delete("/{goal_id}")
async def delete_goal(goal_id: uuid.UUID, principal: Writer, context: Ctx, db: Db) -> Message:
    goal = await _editable(db, principal, goal_id)
    record(db, principal, goal, "deleted")
    await db.delete(goal)
    await db.commit()
    context.events.publish(principal.tenant.id, Event("goals"))
    return Message(detail="Objetivo borrado.")
