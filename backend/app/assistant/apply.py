"""Aplica lo que una persona ha confirmado, con sus permisos y sus avisos."""

from __future__ import annotations

import datetime as dt
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.proposals import (
    CreateRegister,
    CreateRisk,
    CreateTask,
    ProjectChange,
    UpdateTask,
)
from app.auth.deps import Principal
from app.errors import ConflictError
from app.models import CommentTarget, Project, Task
from app.services.items import change_task, create_register_item, create_risk, create_task


class Applied(NamedTuple):
    target: CommentTarget
    key: str
    title: str
    # Falso si ya existía y solo se ha cambiado.
    is_new: bool
    # Acción que queda en el registro de actividad.
    action: str


async def apply_change(
    db: AsyncSession,
    principal: Principal,
    project: Project,
    item: ProjectChange,
    today: dt.date,
) -> Applied:
    """No confirma: quien llama decide cuántos cambios van juntos."""
    match item:
        case CreateTask():
            task = await create_task(db, principal, project, item.body, today)
            return Applied(CommentTarget.TASK, task.key, task.title, True, "task.created")
        case UpdateTask():
            found = await db.scalar(
                select(Task).where(Task.project_id == project.id, Task.key == item.task)
            )
            if found is None:
                raise ConflictError(f"La tarea {item.task} ya no existe.")
            await change_task(db, principal, project, found, item.body, today)
            return Applied(CommentTarget.TASK, found.key, found.title, False, "task.updated")
        case CreateRisk():
            risk = await create_risk(db, principal, project, item.body, today)
            return Applied(CommentTarget.RISK, risk.key, risk.description, True, "risk.created")
        case CreateRegister():
            entry = await create_register_item(db, principal, project, item.body, today)
            return Applied(CommentTarget.REGISTER, entry.key, entry.title, True, "register.created")
