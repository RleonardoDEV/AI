"""Escrituras sobre los datos de un proyecto.

Todas pasan por `commit_change`: sube la revisión (invalida los análisis), deja
rastro de auditoría y avisa a los demás dispositivos.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, TypeVar

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.authz.projects import require_project
from app.context import AppContext
from app.errors import ConflictError, InvalidError, NotFoundError
from app.models import (
    Comment,
    CommentTarget,
    Project,
    RegisterItem,
    Resource,
    Risk,
    Task,
    utcnow,
)
from app.models.project import new_revision
from app.schemas.domain import RegisterKind, RegisterStatus, TaskStatus
from app.schemas.inputs import TaskIn
from app.services import audit
from app.services.events import Event
from app.services.inbox import flush_notices

M = TypeVar("M")

_CLOSED = (RegisterStatus.RESOLVED, RegisterStatus.REJECTED)
KEY_PREFIX = {
    RegisterKind.ISSUE: "I",
    RegisterKind.CHANGE: "C",
    RegisterKind.DECISION: "D",
}


async def editable_project(
    db: AsyncSession, principal: Principal, project_id: uuid.UUID
) -> Project:
    project = await require_project(db, principal, project_id, write=True)
    if project.archived_at is not None:
        raise ConflictError("El proyecto está archivado. Restáuralo para modificarlo.")
    return project


async def commit_change(
    context: AppContext,
    db: AsyncSession,
    principal: Principal,
    project: Project,
    action: str,
    **detail: Any,
) -> None:
    project.revision = new_revision()
    project.updated_at = utcnow()
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action=action,
        project_id=project.id,
        **detail,
    )
    await db.commit()
    context.events.publish(principal.tenant.id, Event("project", project.id))
    flush_notices(context, db, principal.tenant.id)


async def child(db: AsyncSession, model: type[M], project: Project, item_id: uuid.UUID) -> M:
    """Un elemento del proyecto. Se filtra por proyecto: el id no basta."""
    table: Any = model
    found = await db.scalar(
        select(model).where(table.id == item_id, table.project_id == project.id)
    )
    if found is None:
        raise NotFoundError("Este elemento ya no existe.")
    return found


async def next_key(db: AsyncSession, model: Any, project_id: uuid.UUID, prefix: str) -> str:
    keys = await db.scalars(
        select(model.key).where(model.project_id == project_id, model.key.like(f"{prefix}-%"))
    )
    pattern = re.compile(rf"{re.escape(prefix)}-(\d+)")
    numbers = [int(m.group(1)) for k in keys if (m := pattern.fullmatch(k))]
    return f"{prefix}-{max(numbers, default=0) + 1}"


def _check_order(start: dt.date | None, end: dt.date | None, what: str) -> None:
    if start is not None and end is not None and end < start:
        raise InvalidError(f"La fecha de fin {what} es anterior a la de inicio.")


# ── Tareas ──────────────────────────────────────────────────────────────────
def _enter_status(task: Task, status: TaskStatus, today: dt.date) -> None:
    """Completa lo que un cambio de estado implica, sin inventar cifras."""
    if status is not TaskStatus.BLOCKED:
        task.blocked_since = None
        task.blocked_reason = None
    match status:
        case TaskStatus.DONE:
            task.actual_end = task.actual_end or today
            start = task.actual_start or task.planned_start or task.actual_end
            task.actual_start = min(start, task.actual_end)
            task.progress_pct = 100.0
        case TaskStatus.IN_PROGRESS | TaskStatus.BLOCKED:
            task.actual_end = None
            if task.progress_pct == 100:
                # Se reabre: cuánto queda ya no se sabe.
                task.progress_pct = None
            if status is TaskStatus.BLOCKED:
                task.blocked_since = task.blocked_since or today
            else:
                task.actual_start = task.actual_start or today
        case TaskStatus.NOT_STARTED:
            task.actual_start = None
            task.actual_end = None
            task.progress_pct = None
        case TaskStatus.CANCELLED:
            task.actual_end = None


def _infer_status(task: Task, changes: Mapping[str, Any]) -> TaskStatus:
    status = TaskStatus(task.status)
    if "status" in changes:
        return status
    progress = changes.get("progress_pct")
    if progress == 100 or changes.get("actual_end"):
        return TaskStatus.DONE
    if progress and status is TaskStatus.NOT_STARTED:
        return TaskStatus.IN_PROGRESS
    if progress is not None and status is TaskStatus.DONE:
        return TaskStatus.IN_PROGRESS
    return status


def apply_task_changes(task: Task, changes: Mapping[str, Any], today: dt.date) -> None:
    previous = TaskStatus(task.status) if task.status else TaskStatus.NOT_STARTED
    window = task.planned_start, task.planned_end
    for name, value in changes.items():
        setattr(task, name, value)
    if task.milestone:
        # Un hito es un instante: no dura ni consume horas.
        task.planned_start = task.planned_end = task.planned_end or task.planned_start
        task.estimated_hours = None
    if (task.planned_start, task.planned_end) != window:
        # Lo que calculó el reajuste valía para las fechas que propuso.
        task.effort_days = None
    status = _infer_status(task, changes)
    task.status = status
    if status is not previous:
        _enter_status(task, status, today)
        # Lo que se declara en la misma petición manda sobre lo deducido.
        for name in ("actual_start", "actual_end", "blocked_since", "blocked_reason"):
            if changes.get(name) is not None:
                setattr(task, name, changes[name])
    _check_order(task.planned_start, task.planned_end, "planificada")
    _check_order(task.actual_start, task.actual_end, "real")


def _find_cycle(graph: Mapping[str, Collection[str]], start: str) -> list[str] | None:
    """Camino que vuelve a `start` siguiendo dependencias, si existe."""
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    seen: set[str] = set()
    while stack:
        key, path = stack.pop()
        for dependency in graph.get(key, ()):
            if dependency == start:
                return [*path, start]
            if dependency not in seen:
                seen.add(dependency)
                stack.append((dependency, [*path, dependency]))
    return None


async def check_dependencies(
    db: AsyncSession, project: Project, key: str, depends_on: Iterable[str], before: Iterable[str]
) -> list[str]:
    wanted = list(dict.fromkeys(depends_on))
    rows = (
        await db.execute(select(Task.key, Task.depends_on).where(Task.project_id == project.id))
    ).all()
    graph: dict[str, Collection[str]] = {k: d or () for k, d in rows}
    if key in wanted:
        raise InvalidError("Una tarea no puede depender de sí misma.")
    # Las referencias rotas que ya venían de una importación no impiden editar.
    unknown = [d for d in wanted if d not in graph and d not in set(before)]
    if unknown:
        raise InvalidError(f"No existe ninguna tarea «{unknown[0]}» en este proyecto.")
    graph[key] = wanted
    cycle = _find_cycle(graph, key)
    if cycle:
        raise InvalidError(f"Esa dependencia crea un ciclo: {' → '.join(cycle)}.")
    return wanted


def new_plan(project: Project, plan: Sequence[TaskIn], today: dt.date) -> list[Task]:
    """Tareas de un plan que se crea de una vez. Se valida entero antes de guardar nada."""
    keys = [t.key or f"T-{number}" for number, t in enumerate(plan, start=1)]
    repeated = next((k for k in keys if keys.count(k) > 1), None)
    if repeated:
        raise InvalidError(f"El código {repeated} está repetido en el plan.")
    graph = {k: list(dict.fromkeys(t.depends_on)) for k, t in zip(keys, plan, strict=True)}
    for key, wanted in graph.items():
        unknown = next((d for d in wanted if d not in graph), None)
        if unknown:
            raise InvalidError(f"{key} depende de {unknown}, que no está en el plan.")
        if cycle := _find_cycle(graph, key):
            raise InvalidError(f"Esa dependencia crea un ciclo: {' → '.join(cycle)}.")
    tasks = []
    for position, (key, body) in enumerate(zip(keys, plan, strict=True), start=1):
        task = Task(
            tenant_id=project.tenant_id,
            project_id=project.id,
            key=key,
            status=TaskStatus.NOT_STARTED,
            position=float(position),
            depends_on=graph[key],
        )
        fields = body.model_dump(exclude={"key", "depends_on"}, exclude_none=True)
        apply_task_changes(task, fields, today)
        tasks.append(task)
    return tasks


async def next_position(db: AsyncSession, project_id: uuid.UUID) -> float:
    top = await db.scalar(select(func.max(Task.position)).where(Task.project_id == project_id))
    return (top or 0.0) + 1.0


async def forget_comments(
    db: AsyncSession, project: Project, target: CommentTarget, key: str
) -> None:
    """La conversación se va con su elemento: el código puede volver a usarse."""
    await db.execute(
        delete(Comment).where(
            Comment.project_id == project.id, Comment.target == target, Comment.key == key
        )
    )


async def forget_dependency(db: AsyncSession, project: Project, key: str) -> None:
    """Al borrar una tarea, las que la esperaban dejan de hacerlo."""
    tasks = await db.scalars(select(Task).where(Task.project_id == project.id))
    for task in tasks:
        if key in (task.depends_on or ()):
            task.depends_on = [d for d in task.depends_on if d != key]


# ── Registro y equipo ───────────────────────────────────────────────────────
def apply_register_changes(item: RegisterItem, changes: Mapping[str, Any], today: dt.date) -> None:
    was_closed = item.status in _CLOSED
    for name, value in changes.items():
        setattr(item, name, value)
    is_closed = item.status in _CLOSED
    if is_closed and item.closed_on is None:
        item.closed_on = today
    elif not is_closed:
        item.closed_on = None
        if was_closed:
            item.reopened = (item.reopened or 0) + 1
    _check_order(item.raised_on, item.closed_on, "del registro")


async def rename_person(db: AsyncSession, project: Project, old: str, new: str) -> None:
    """Las tareas citan a la persona por su nombre: se actualizan a la vez."""
    for model in (Task, Risk, RegisterItem):
        await db.execute(
            update(model)
            .where(model.project_id == project.id, model.owner == old)
            .values(owner=new)
            .execution_options(synchronize_session="fetch")
        )


def apply_resource_changes(item: Resource, changes: Mapping[str, Any]) -> None:
    for name, value in changes.items():
        setattr(item, name, value)
    _check_order(item.available_from, item.available_to, "de disponibilidad")
