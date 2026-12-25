"""Qué proyectos puede ver y modificar cada persona.

Todo acceso a datos de proyecto pasa por aquí, también el del copiloto: la
autorización se resuelve en código antes de que el modelo vea nada (docs/04).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.errors import ForbiddenError
from app.models import Project, ProjectAccess, ProjectRole

# El mismo mensaje para "no existe" y "no es tuyo": no se revela cuál de los dos.
_DENIED = "Este proyecto no existe o no tienes acceso a él."


def visible_projects(principal: Principal) -> Select[Project]:
    query = select(Project).where(Project.tenant_id == principal.tenant.id)
    if principal.is_admin:
        return query
    mine = select(ProjectAccess.project_id).where(
        ProjectAccess.user_id == principal.user.id,
        ProjectAccess.tenant_id == principal.tenant.id,
    )
    return query.where(Project.id.in_(mine))


async def list_projects(
    db: AsyncSession, principal: Principal, *, include_archived: bool = False
) -> Sequence[Project]:
    query = visible_projects(principal).order_by(Project.code)
    if not include_archived:
        query = query.where(Project.archived_at.is_(None))
    return (await db.scalars(query)).all()


async def choose_projects(
    db: AsyncSession, principal: Principal, ids: Collection[uuid.UUID]
) -> list[Project]:
    """Los proyectos pedidos o, si no se pide ninguno, los que cuentan en la cartera.

    Pedir uno ajeno es un error. Uno archivado ya no cuenta, pero quien lo pide lo puede leer.
    """
    wanted = set(ids)
    visible = await list_projects(db, principal, include_archived=bool(wanted))
    chosen = [p for p in visible if not wanted or p.id in wanted]
    if len(chosen) < len(wanted):
        raise ForbiddenError(
            "Alguno de los proyectos no existe o no tienes acceso a él.", code="project_denied"
        )
    return chosen


async def require_project(
    db: AsyncSession, principal: Principal, project_id: uuid.UUID, *, write: bool = False
) -> Project:
    project = await db.scalar(visible_projects(principal).where(Project.id == project_id))
    if project is None:
        raise ForbiddenError(_DENIED, code="project_denied")
    if write and not await can_edit(db, principal, project_id):
        raise ForbiddenError("Solo tienes permiso de lectura en este proyecto.")
    return project


async def can_edit(db: AsyncSession, principal: Principal, project_id: uuid.UUID) -> bool:
    if principal.is_admin:
        return True
    if not principal.can_write:
        return False
    role = await db.scalar(
        select(ProjectAccess.role).where(
            ProjectAccess.project_id == project_id, ProjectAccess.user_id == principal.user.id
        )
    )
    return role in (ProjectRole.OWNER, ProjectRole.EDITOR)
