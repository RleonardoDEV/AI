"""Objetivos guardados: quién los ve, de dónde salen sus valores y cómo se cierran."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.authz.access import DataAccess
from app.context import AppContext
from app.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from app.intelligence.goals import (
    GoalState,
    KeyResult,
    Reading,
    Standing,
    assess,
    describe_goal,
    value_at_start,
)
from app.intelligence.kpi.catalog import Kpi
from app.models import AppUser, Goal, NoticeKind, Project, Tenant, utcnow
from app.schemas.goals import CheckIn, GoalIn, GoalPatch, ResultIn, check_period
from app.services import audit
from app.services.inbox import Notice, notify
from app.services.kpis import MetricHistory, current_metrics, workspace_kpis
from app.services.workspace import WorkspaceSettings

MAX_GOALS = 200
# Valores anotados a mano que se recuerdan de cada resultado.
_MAX_LOG = 200
_ORDER = {GoalState.ACTIVE: 0, GoalState.ENDED: 1, GoalState.UPCOMING: 2, GoalState.CLOSED: 3}


@dataclass(frozen=True, slots=True)
class GoalView:
    goal: Goal
    projects: tuple[Project, ...]
    standing: Standing
    currency: str

    @property
    def summary(self) -> str:
        return describe_goal(self.standing, self.goal.starts_on, self.goal.ends_on)


def read_results(goal: Goal) -> list[KeyResult]:
    return [KeyResult.model_validate(r) for r in goal.results]


def write_results(goal: Goal, results: Sequence[KeyResult]) -> None:
    goal.results = [r.model_dump(mode="json") for r in results]


def _scope(goal: Goal) -> frozenset[uuid.UUID]:
    return frozenset(uuid.UUID(str(i)) for i in goal.scope)


# ── Quién ───────────────────────────────────────────────────────────────────
def can_see(access: DataAccess, goal: Goal) -> bool:
    """Como un informe: sus cifras resumen esos proyectos, así que hay que verlos todos."""
    if access.principal.is_admin:
        return True
    scope = _scope(goal) & access.existing if goal.scope else access.existing
    if not scope:
        # Todos sus proyectos se han borrado: queda para quien lo llevaba.
        return access.principal.user.id in (goal.owner_id, goal.created_by)
    return scope <= access.visible


def can_change(access: DataAccess, goal: Goal) -> bool:
    person = access.principal
    return person.can_write and (
        person.is_admin or person.user.id in (goal.owner_id, goal.created_by)
    )


async def require_goal(
    db: AsyncSession, access: DataAccess, goal_id: uuid.UUID, *, write: bool = False
) -> Goal:
    goal = await db.scalar(
        select(Goal).where(Goal.id == goal_id, Goal.tenant_id == access.principal.tenant.id)
    )
    if goal is None or not can_see(access, goal):
        raise NotFoundError("Este objetivo no existe o no tienes acceso a todos sus proyectos.")
    if write and not can_change(access, goal):
        raise ForbiddenError("Solo puede cambiarlo quien lo lleva, quien lo creó o administración.")
    return goal


async def _owner(
    db: AsyncSession, principal: Principal, owner_id: uuid.UUID, scope: Collection[uuid.UUID]
) -> AppUser:
    """Quien se hace cargo tiene que poder ver lo que mide."""
    user = await db.scalar(
        select(AppUser).where(
            AppUser.id == owner_id,
            AppUser.tenant_id == principal.tenant.id,
            AppUser.is_active.is_(True),
        )
    )
    if user is None:
        raise InvalidError("La persona elegida no tiene una cuenta activa en este espacio.")
    access = await DataAccess.load(db, Principal(user, principal.tenant, user.id))
    if not (set(scope) or access.existing) <= access.visible:
        raise InvalidError(f"{user.name} no tiene acceso a todos los proyectos del objetivo.")
    return user


def _check_scope(access: DataAccess, ids: Collection[uuid.UUID]) -> list[str]:
    if not ids and not access.existing <= access.visible:
        raise InvalidError(
            "No ves toda la cartera. Elige con qué proyectos se mide el objetivo.", code="scope"
        )
    if not set(ids) <= access.visible:
        raise ForbiddenError(
            "Alguno de los proyectos no existe o no tienes acceso a él.", code="project_denied"
        )
    return [str(i) for i in dict.fromkeys(ids)]


# ── Con qué se calcula ──────────────────────────────────────────────────────
async def _projects_of(db: AsyncSession, tenant: Tenant, goal: Goal) -> tuple[Project, ...]:
    query = select(Project).where(Project.tenant_id == tenant.id).order_by(Project.code)
    # Un proyecto elegido cuenta aunque se archive: su resultado es parte del objetivo.
    chosen = Project.id.in_(_scope(goal)) if goal.scope else Project.archived_at.is_(None)
    return tuple(await db.scalars(query.where(chosen)))


class _Metrics:
    """Métricas por conjunto de proyectos. Varios objetivos suelen mirar los mismos."""

    def __init__(self, context: AppContext, db: AsyncSession, tenant: Tenant) -> None:
        self._context, self._db, self._tenant = context, db, tenant
        self._known: dict[tuple[uuid.UUID, ...], tuple[Any, MetricHistory]] = {}

    async def of(self, projects: Sequence[Project]) -> tuple[Any, MetricHistory]:
        key = tuple(p.id for p in projects)
        if key not in self._known:
            self._known[key] = (
                await current_metrics(self._context, self._db, self._tenant, projects)
                if projects
                else ({}, [])
            )
        return self._known[key]


def _currency(projects: Sequence[Project], tenant: Tenant) -> str:
    codes = {p.currency for p in projects}
    return codes.pop() if len(codes) == 1 else WorkspaceSettings.of(tenant).currency


async def view_goals(
    context: AppContext, db: AsyncSession, tenant: Tenant, goals: Sequence[Goal]
) -> list[GoalView]:
    kpis = await workspace_kpis(db, tenant.id) if goals else {}
    source, views = _Metrics(context, db, tenant), []
    for goal in goals:
        projects = await _projects_of(db, tenant, goal)
        metrics, history = await source.of(projects)
        standing = assess(
            read_results(goal),
            kpis,
            metrics,
            history,
            starts_on=goal.starts_on,
            ends_on=goal.ends_on,
            today=context.today(),
            is_closed=goal.closed_at is not None,
        )
        views.append(GoalView(goal, projects, standing, _currency(projects, tenant)))
    return views


async def list_goals(
    context: AppContext,
    db: AsyncSession,
    principal: Principal,
    *,
    project_id: uuid.UUID | None = None,
    include_closed: bool = False,
) -> list[GoalView]:
    """Los que ve esta persona. Primero los que están en marcha y peor van."""
    query = select(Goal).where(Goal.tenant_id == principal.tenant.id).order_by(Goal.created_at)
    if not include_closed:
        query = query.where(Goal.closed_at.is_(None))
    access = await DataAccess.load(db, principal)
    goals = [g for g in await db.scalars(query) if can_see(access, g)]
    if project_id is not None:
        goals = [g for g in goals if not g.scope or project_id in _scope(g)]
    views = await view_goals(context, db, principal.tenant, goals)
    return sorted(
        views,
        key=lambda v: (_ORDER[v.standing.state], -v.standing.status.rank, v.goal.ends_on),
    )


# ── Crear y cambiar ─────────────────────────────────────────────────────────
def _result(body: ResultIn, old: KeyResult | None, kpis: dict[str, Kpi], begin: Any) -> KeyResult:
    if old is not None and old.kpi != body.kpi:
        # Se mide de otra forma: ni el punto de partida ni lo anotado valen.
        old = None
    identifier = body.id if old is not None and body.id else uuid.uuid4().hex[:12]
    if body.kpi is None:
        assert body.name is not None
        return KeyResult(
            id=identifier,
            name=body.name,
            unit=body.unit or (old.unit if old else "number"),
            start=body.start,
            target=body.target,
            log=old.log if old else (),
        )
    kpi = kpis.get(body.kpi)
    if kpi is None:
        if old is None:
            raise InvalidError("Este KPI no existe.")
        # Lo borraron después: el resultado se queda sin medida, pero se puede editar el resto.
        name = body.name or old.name
        return old.model_copy(update={"name": name, "target": body.target, "final": None})
    return KeyResult(
        id=identifier,
        name=body.name or kpi.name,
        kpi=kpi.key,
        unit=kpi.unit,
        start=body.start if body.start is not None else begin(kpi, old),
        target=body.target,
    )


async def _build(
    context: AppContext,
    db: AsyncSession,
    principal: Principal,
    goal: Goal,
    results: Sequence[ResultIn],
    *,
    keep_start: bool,
) -> None:
    kpis = await workspace_kpis(db, principal.tenant.id)
    before = {r.id: r for r in read_results(goal)}
    projects = await _projects_of(db, principal.tenant, goal)
    metrics, history = await _Metrics(context, db, principal.tenant).of(projects)

    def begin(kpi: Kpi, old: KeyResult | None) -> float | None:
        if old is not None and keep_start:
            return old.start
        if goal.starts_on > context.today():
            # Se sabrá el día que empiece: hasta entonces puede cambiar.
            return None
        return value_at_start(kpi, metrics, history, goal.starts_on)

    write_results(goal, [_result(r, before.get(r.id or ""), kpis, begin) for r in results])


async def draft_goal(
    context: AppContext, db: AsyncSession, principal: Principal, body: GoalIn
) -> Goal:
    """El objetivo sin guardar, con el punto de partida de cada resultado ya calculado."""
    access = await DataAccess.load(db, principal)
    scope = _check_scope(access, body.project_ids)
    owner_id = body.owner_id or principal.user.id
    if owner_id != principal.user.id:
        await _owner(db, principal, owner_id, body.project_ids)
    goal = Goal(
        id=uuid.uuid4(),
        tenant_id=principal.tenant.id,
        name=body.name,
        description=body.description or None,
        owner_id=owner_id,
        created_by=principal.user.id,
        starts_on=body.starts_on,
        ends_on=body.ends_on,
        scope=scope,
        results=[],
        closed_at=None,
        version=1,
    )
    await _build(context, db, principal, goal, body.results, keep_start=False)
    return goal


def record(db: AsyncSession, principal: Principal, goal: Goal, what: str, **detail: Any) -> None:
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action=f"goal.{what}",
        goal_id=str(goal.id),
        **detail,
    )


async def _tell_owner(db: AsyncSession, principal: Principal, goal: Goal) -> None:
    if goal.owner_id is None or goal.owner_id == principal.user.id:
        return
    await notify(
        db,
        principal.tenant.id,
        {goal.owner_id},
        Notice(
            kind=NoticeKind.ASSIGNED,
            title=f"{principal.user.name} te ha puesto al frente del objetivo «{goal.name}»",
            link=f"/goals/{goal.id}",
            actor=principal.user.name,
            is_priority=True,
        ),
    )


async def create_goal(
    context: AppContext, db: AsyncSession, principal: Principal, body: GoalIn
) -> Goal:
    count = await db.scalar(
        select(func.count(Goal.id)).where(
            Goal.tenant_id == principal.tenant.id, Goal.closed_at.is_(None)
        )
    )
    if (count or 0) >= MAX_GOALS:
        raise ConflictError("Hay demasiados objetivos abiertos. Cierra alguno antes de crear otro.")
    goal = await draft_goal(context, db, principal, body)
    db.add(goal)
    record(db, principal, goal, "created")
    await _tell_owner(db, principal, goal)
    return goal


def require_open(goal: Goal, version: int | None = None) -> None:
    if version is not None and goal.version != version:
        raise ConflictError(
            "Alguien ha cambiado este objetivo mientras lo editabas. Recárgalo antes de guardar.",
            code="version",
        )
    if goal.closed_at is not None:
        raise ConflictError("El objetivo está cerrado. Vuelve a abrirlo para cambiarlo.")


def _reuse(result: KeyResult) -> ResultIn:
    """Un resultado guardado como se enviaría para dejarlo igual."""
    own = result.kpi is None
    return ResultIn(
        id=result.id,
        name=result.name,
        kpi=result.kpi,
        unit=result.unit if own else None,
        start=result.start if own else None,
        target=result.target,
    )


async def change_goal(
    context: AppContext, db: AsyncSession, principal: Principal, goal: Goal, body: GoalPatch
) -> None:
    require_open(goal, body.version)
    sent = body.model_fields_set
    before = (goal.starts_on, tuple(goal.scope), goal.owner_id)
    if body.name is not None:
        goal.name = body.name
    if "description" in sent:
        goal.description = body.description or None
    goal.starts_on = body.starts_on or goal.starts_on
    goal.ends_on = body.ends_on or goal.ends_on
    try:
        check_period(goal.starts_on, goal.ends_on)
    except ValueError as error:
        raise InvalidError(str(error)) from error
    if body.project_ids is not None:
        access = await DataAccess.load(db, principal)
        goal.scope = _check_scope(access, body.project_ids)
    if body.owner_id is not None:
        goal.owner_id = body.owner_id
    is_same = before[:2] == (goal.starts_on, tuple(goal.scope))
    if goal.owner_id is not None and before != (goal.starts_on, tuple(goal.scope), goal.owner_id):
        await _owner(db, principal, goal.owner_id, _scope(goal))
    results = body.results or [_reuse(r) for r in read_results(goal)]
    # Con otras fechas u otros proyectos, el punto de partida es otro. Y también se borra
    # el valor final: si se amplía el plazo, el objetivo vuelve a estar en marcha.
    await _build(context, db, principal, goal, results, keep_start=is_same)
    record(db, principal, goal, "updated", fields=sorted(sent - {"version"}))
    if goal.owner_id != before[2]:
        await _tell_owner(db, principal, goal)


def check_in(
    db: AsyncSession, principal: Principal, goal: Goal, body: CheckIn, today: dt.date
) -> None:
    """Anota valores que la aplicación no puede medir."""
    require_open(goal)
    day = body.on or today
    if not goal.starts_on <= day <= today:
        raise InvalidError("La fecha tiene que estar entre el inicio del objetivo y hoy.")
    results = {r.id: r for r in read_results(goal)}
    for item in body.values:
        found = results.get(item.id)
        if found is None:
            raise NotFoundError("Este resultado ya no está en el objetivo.")
        if found.kpi is not None:
            raise InvalidError(f"«{found.name}» se mide solo, con su KPI.")
        log = [r for r in found.log if r.on != day] + [Reading(on=day, value=item.value)]
        log.sort(key=lambda r: r.on)
        results[item.id] = found.model_copy(update={"log": tuple(log[-_MAX_LOG:]), "final": None})
    write_results(goal, list(results.values()))
    record(db, principal, goal, "measured", results=len(body.values))


def _settle(goal: Goal, standing: Standing) -> None:
    """Fija los valores de hoy: desde aquí, el objetivo cuenta lo que pasó."""
    write_results(goal, [r.result.model_copy(update={"final": r.value}) for r in standing.results])


async def close_goal(
    context: AppContext, db: AsyncSession, principal: Principal, goal: Goal
) -> None:
    require_open(goal)
    [view] = await view_goals(context, db, principal.tenant, [goal])
    if view.standing.state is GoalState.UPCOMING:
        raise ConflictError("Este objetivo todavía no ha empezado. Bórralo si ya no hace falta.")
    _settle(goal, view.standing)
    goal.closed_at = utcnow()
    record(db, principal, goal, "closed", progress=round(view.standing.progress or 0))


def reopen_goal(db: AsyncSession, principal: Principal, goal: Goal) -> None:
    if goal.closed_at is None:
        return
    goal.closed_at = None
    write_results(goal, [r.model_copy(update={"final": None}) for r in read_results(goal)])
    record(db, principal, goal, "reopened")


def _is_waiting(goal: Goal, today: dt.date) -> bool:
    results = read_results(goal)
    if goal.ends_on < today:
        return all(r.final is None for r in results)
    return any(r.start is None for r in results)


async def settle_goals(context: AppContext, db: AsyncSession, tenant: Tenant) -> None:
    """Fija de dónde parten los que empiezan y cómo quedan los que acaban.

    Así lo que pase antes o después del plazo no cambia el resultado.
    """
    today = context.today()
    rows = await db.scalars(
        select(Goal).where(
            Goal.tenant_id == tenant.id, Goal.closed_at.is_(None), Goal.starts_on <= today
        )
    )
    waiting = [g for g in rows if _is_waiting(g, today)]
    for view in await view_goals(context, db, tenant, waiting):
        if view.standing.state is GoalState.ACTIVE:
            write_results(view.goal, [r.result for r in view.standing.results])
            continue
        if view.standing.progress is None:
            continue
        _settle(view.goal, view.standing)
        if view.goal.owner_id is not None:
            await notify(
                db,
                tenant.id,
                {view.goal.owner_id},
                Notice(
                    kind=NoticeKind.ALERT,
                    title=f"Ha terminado el plazo de «{view.goal.name}»",
                    body=f"{view.summary} Ciérralo o amplía el plazo.",
                    link=f"/goals/{view.goal.id}",
                    is_priority=True,
                    group=f"goal:{view.goal.id}",
                ),
            )
