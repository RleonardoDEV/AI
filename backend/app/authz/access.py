"""Qué proyectos ve y cambia una persona, resuelto una vez por petición.

Lo usa lo que resume varios proyectos, como un informe o un objetivo: solo lo abre
quien puede verlos todos. Retirar el acceso a uno cierra también lo que lo incluye.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Self

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.authz.projects import visible_projects
from app.models import Project, ProjectAccess, ProjectRole


@dataclass(frozen=True, slots=True)
class DataAccess:
    principal: Principal
    visible: frozenset[uuid.UUID]
    editable: frozenset[uuid.UUID]
    existing: frozenset[uuid.UUID]

    @classmethod
    async def load(cls, db: AsyncSession, principal: Principal) -> Self:
        existing = frozenset(
            await db.scalars(select(Project.id).where(Project.tenant_id == principal.tenant.id))
        )
        if principal.is_admin:
            return cls(principal, existing, existing, existing)
        mine = visible_projects(principal).with_only_columns(Project.id)
        editable = select(ProjectAccess.project_id).where(
            ProjectAccess.user_id == principal.user.id,
            ProjectAccess.tenant_id == principal.tenant.id,
            ProjectAccess.role.in_((ProjectRole.OWNER, ProjectRole.EDITOR)),
        )
        return cls(
            principal,
            frozenset(await db.scalars(mine)),
            frozenset(await db.scalars(editable)),
            existing,
        )
