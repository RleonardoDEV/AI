"""Rutinas: trabajo que la aplicación repite sola, por calendario o al cumplirse algo.

Aquí se definen y se cambian; las ejecuta `routine_runs`. Qué se mira y qué se hace está
escrito en la rutina y se puede leer: no hay ningún modelo decidiendo.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.authz.projects import list_projects, require_project
from app.context import AppContext
from app.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.routines import next_moment
from app.models import Routine, Tenant, utcnow
from app.reports.templates import report_templates
from app.schemas.routines import (
    Action,
    CalendarTrigger,
    HealthTrigger,
    ItemTrigger,
    KpiTrigger,
    NotifyAction,
    ReportAction,
    RoutineIn,
    TaskAction,
    Trigger,
)
from app.services import audit
from app.services.inbox import cut
from app.services.kpis import workspace_kpis
from app.services.workspace import WorkspaceSettings

_MAX_PER_PERSON = 40

_TRIGGER: TypeAdapter[Trigger] = TypeAdapter(Trigger)
_ACTION: TypeAdapter[Action] = TypeAdapter(Action)
_TEMPLATES = Path(__file__).parents[1] / "intelligence" / "routines.yaml"
_NAMES = {
    "blocked": "Tareas bloqueadas",
    "overdue": "Tareas vencidas",
    "due": "Tareas que vencen pronto",
    "undecided": "Decisiones sin tomar",
}


# ── Plantillas ──────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class RoutineTemplate:
    key: str
    name: str
    description: str
    needs_project: bool
    trigger: Trigger
    action: Action


@lru_cache(maxsize=1)
def routine_templates() -> tuple[RoutineTemplate, ...]:
    return tuple(
        RoutineTemplate(
            key=raw["key"],
            name=raw["name"],
            description=raw["description"],
            needs_project=raw["needs_project"],
            trigger=read_trigger(raw["trigger"]),
            action=read_action(raw["action"]),
        )
        for raw in yaml.safe_load(_TEMPLATES.read_text(encoding="utf-8"))
    )


def read_trigger(raw: Mapping[str, Any]) -> Trigger:
    return _TRIGGER.validate_python(raw)


def read_action(raw: Mapping[str, Any]) -> Action:
    return _ACTION.validate_python(raw)


# ── Crear y cambiar ─────────────────────────────────────────────────────────
def is_private(action: Action) -> bool:
    """Solo avisa a su dueño: no toca nada ni molesta a nadie más."""
    return isinstance(action, NotifyAction) and action.to == "me"


async def check_routine(db: AsyncSession, principal: Principal, body: RoutineIn) -> None:
    """Que se pueda cumplir, y que quien la crea pueda hacer por su cuenta lo mismo."""
    trigger, action = body.trigger, body.action
    private = is_private(action)
    if not private and not principal.can_write:
        raise ForbiddenError("Con permiso de lectura solo puedes crear avisos para ti.")
    if body.project_id is not None:
        project = await require_project(db, principal, body.project_id, write=not private)
        if project.archived_at is not None:
            raise ConflictError("El proyecto está archivado. Restáuralo para usarlo.")
    if isinstance(trigger, KpiTrigger) and trigger.kpi not in await workspace_kpis(
        db, principal.tenant.id
    ):
        raise InvalidError("Este indicador no existe.")
    if isinstance(action, ReportAction):
        template = report_templates().get(action.template)
        if template is None:
            raise InvalidError("Esta plantilla de informe no existe.")
        if template.scope_for(1 if body.project_id else 0) is None:
            raise InvalidError("Este informe es de un solo proyecto. Elige cuál.")
        if body.project_id and "project" not in template.scopes:
            raise InvalidError("Este informe es de toda la cartera. Quita el proyecto.")


def default_name(trigger: Trigger, action: Action, kpis: Mapping[str, Kpi]) -> str:
    match action:
        case ReportAction():
            return report_templates()[action.template].name
        case TaskAction():
            return cut(action.title, 120)
        case NotifyAction():
            pass
    match trigger:
        case ItemTrigger():
            return _NAMES[trigger.kind]
        case HealthTrigger():
            return "Estado del proyecto"
        case KpiTrigger():
            return cut(kpis[trigger.kpi].name, 120)
        case CalendarTrigger():
            return cut(action.message or "Recordatorio", 60)


def first_run(
    context: AppContext, tenant: Tenant, trigger: Trigger, now: dt.datetime
) -> dt.datetime:
    """Una condición se mira cuanto antes: así se ve enseguida que funciona."""
    if not isinstance(trigger, CalendarTrigger):
        return now
    zone = ZoneInfo(context.settings.timezone)
    return next_moment(trigger, now, zone, WorkspaceSettings.of(tenant).calendar())


async def create_routine(
    context: AppContext, db: AsyncSession, principal: Principal, body: RoutineIn
) -> Routine:
    """No confirma la transacción."""
    await check_routine(db, principal, body)
    owned = await db.scalars(select(Routine.id).where(Routine.owner_id == principal.user.id))
    if len(owned.all()) >= _MAX_PER_PERSON:
        raise ConflictError(
            f"Ya tienes {_MAX_PER_PERSON} rutinas. Borra alguna antes de crear otra."
        )
    kpis = await workspace_kpis(db, principal.tenant.id)
    now = utcnow()
    routine = Routine(
        id=uuid.uuid4(),
        tenant_id=principal.tenant.id,
        owner_id=principal.user.id,
        project_id=body.project_id,
        name=body.name or default_name(body.trigger, body.action, kpis),
        trigger=body.trigger.model_dump(mode="json"),
        action=body.action.model_dump(mode="json"),
        is_enabled=body.is_enabled,
        seen=[],
        next_run_at=first_run(context, principal.tenant, body.trigger, now),
    )
    db.add(routine)
    record(db, principal, routine, "created")
    return routine


async def change_routine(
    context: AppContext, db: AsyncSession, principal: Principal, routine: Routine, body: RoutineIn
) -> None:
    await check_routine(db, principal, body)
    trigger = body.trigger.model_dump(mode="json")
    is_new = trigger != routine.trigger or body.project_id != routine.project_id
    if is_new:
        # Lo que ya se avisó era de otra condición.
        routine.seen = []
    if is_new or (body.is_enabled and not routine.is_enabled):
        routine.next_run_at = first_run(context, principal.tenant, body.trigger, utcnow())
    kpis = await workspace_kpis(db, principal.tenant.id)
    routine.name = body.name or default_name(body.trigger, body.action, kpis)
    routine.project_id, routine.trigger = body.project_id, trigger
    routine.action, routine.is_enabled = body.action.model_dump(mode="json"), body.is_enabled
    record(db, principal, routine, "updated")


def switch_routine(
    context: AppContext, db: AsyncSession, principal: Principal, routine: Routine, enabled: bool
) -> None:
    """Pausar o reanudar. Al reanudar no se recupera lo que se saltó."""
    if routine.is_enabled == enabled:
        return
    routine.is_enabled = enabled
    if enabled:
        routine.next_run_at = first_run(
            context, principal.tenant, read_trigger(routine.trigger), utcnow()
        )
    record(db, principal, routine, "resumed" if enabled else "paused")


def record(db: AsyncSession, principal: Principal, routine: Routine, action: str) -> None:
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action=f"routine.{action}",
        project_id=routine.project_id,
        routine_id=str(routine.id),
    )


async def list_routines(db: AsyncSession, principal: Principal) -> list[Routine]:
    """Las propias y las que actúan sobre proyectos que se pueden ver.

    Los avisos que alguien se ha puesto a sí mismo no se enseñan a nadie más.
    """
    visible = {p.id for p in await list_projects(db, principal, include_archived=True)}
    rows = await db.scalars(
        select(Routine)
        .where(Routine.tenant_id == principal.tenant.id)
        .order_by(Routine.created_at, Routine.id)
    )
    return [
        r
        for r in rows
        if r.owner_id == principal.user.id
        or (
            not is_private(read_action(r.action))
            and (principal.is_admin if r.project_id is None else r.project_id in visible)
        )
    ]


async def require_routine(
    db: AsyncSession,
    principal: Principal,
    routine_id: uuid.UUID,
    *,
    change: bool = False,
    manage: bool = False,
) -> Routine:
    """`manage` permite pausar o borrar; `change`, también decidir qué hace."""
    found = next((r for r in await list_routines(db, principal) if r.id == routine_id), None)
    if found is None:
        raise NotFoundError("La rutina no existe o no tienes acceso a ella.")
    is_mine = found.owner_id == principal.user.id
    if not is_mine and (change or (manage and not principal.is_admin)):
        # Actúa con los permisos de quien la creó: nadie más decide qué hace.
        raise ForbiddenError("Solo quien creó la rutina puede cambiarla.")
    return found
