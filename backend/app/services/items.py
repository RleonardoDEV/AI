"""Altas y cambios de los elementos de un proyecto, con los avisos que producen.

Ninguna función confirma la transacción: un formulario guarda un elemento y un acta,
veinte de una vez. O entran todos o ninguno.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.errors import ConflictError
from app.models import CommentTarget, Project, RegisterItem, Risk, Task
from app.schemas.domain import RegisterStatus, TaskStatus
from app.schemas.inputs import Input, RegisterIn, RiskIn, TaskIn, TaskPatch
from app.services.inbox import announce_owner, announce_ready
from app.services.mutations import (
    KEY_PREFIX,
    apply_register_changes,
    apply_task_changes,
    check_dependencies,
    next_key,
    next_position,
)


def sent_fields(body: Input, *required: str) -> dict[str, Any]:
    """Campos enviados. Los obligatorios no se pueden vaciar."""
    data = body.model_dump(exclude_unset=True, mode="python")
    return {k: v for k, v in data.items() if not (v is None and k in required)}


async def create_task(
    db: AsyncSession, principal: Principal, project: Project, body: TaskIn, today: dt.date
) -> Task:
    key = body.key or await next_key(db, Task, project.id, "T")
    if body.key and await db.scalar(
        select(Task.id).where(Task.project_id == project.id, Task.key == key)
    ):
        raise ConflictError(f"Ya hay una tarea con el código {key}.")
    task = Task(
        tenant_id=project.tenant_id,
        project_id=project.id,
        key=key,
        status=TaskStatus.NOT_STARTED,
        position=await next_position(db, project.id),
        depends_on=await check_dependencies(db, project, key, body.depends_on, ()),
    )
    fields = body.model_dump(exclude={"key", "depends_on"}, exclude_none=True)
    apply_task_changes(task, fields, today)
    db.add(task)
    await announce_owner(
        db, principal, project, CommentTarget.TASK, [(key, task.title)], task.owner
    )
    return task


async def change_task(
    db: AsyncSession,
    principal: Principal,
    project: Project,
    task: Task,
    body: TaskPatch,
    today: dt.date,
) -> list[str]:
    """Devuelve los campos que se han cambiado."""
    changes = sent_fields(
        body, "title", "status", "milestone", "critical", "depends_on", "checklist", "position"
    )
    owner, status = task.owner, task.status
    if "depends_on" in changes:
        changes["depends_on"] = await check_dependencies(
            db, project, task.key, changes["depends_on"], task.depends_on or ()
        )
    apply_task_changes(task, changes, today)
    if task.owner != owner:
        await announce_owner(
            db, principal, project, CommentTarget.TASK, [(task.key, task.title)], task.owner
        )
    if task.status != status and task.status == TaskStatus.DONE:
        await announce_ready(db, principal, project, {task.key})
    return sorted(changes)


async def create_risk(
    db: AsyncSession, principal: Principal, project: Project, body: RiskIn, today: dt.date
) -> Risk:
    key = await next_key(db, Risk, project.id, "R")
    risk = Risk(tenant_id=project.tenant_id, project_id=project.id, key=key, **body.model_dump())
    risk.identified_on = risk.identified_on or today
    db.add(risk)
    await announce_owner(
        db, principal, project, CommentTarget.RISK, [(key, risk.description)], risk.owner
    )
    return risk


async def create_register_item(
    db: AsyncSession, principal: Principal, project: Project, body: RegisterIn, today: dt.date
) -> RegisterItem:
    key = await next_key(db, RegisterItem, project.id, KEY_PREFIX[body.kind])
    item = RegisterItem(
        tenant_id=project.tenant_id,
        project_id=project.id,
        key=key,
        kind=body.kind,
        status=RegisterStatus.OPEN,
        reopened=0,
    )
    fields = body.model_dump(exclude={"kind"})
    fields["raised_on"] = body.raised_on or today
    apply_register_changes(item, fields, today)
    # Empezar a registrar es lo que da sentido a medir calidad, alcance y cliente.
    project.tracks_register = True
    db.add(item)
    await announce_owner(
        db, principal, project, CommentTarget.REGISTER, [(key, item.title)], item.owner
    )
    return item
