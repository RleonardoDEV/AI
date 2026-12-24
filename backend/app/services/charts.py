"""Datos de los gráficos, siempre limitados a lo que cada persona puede ver."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.authz.projects import list_projects
from app.charts.rows import ChartSource, ProjectSlice, display_names
from app.context import AppContext
from app.errors import ForbiddenError
from app.services.kpis import workspace_kpis
from app.services.projects import analyze_projects
from app.services.snapshots import load_history
from app.services.workspace import WorkspaceSettings


async def chart_source(
    context: AppContext,
    db: AsyncSession,
    principal: Principal,
    project_ids: Collection[uuid.UUID] | None = None,
) -> ChartSource:
    """Proyectos pedidos, o todos los visibles. Pedir uno ajeno es un error."""
    visible = await list_projects(db, principal)
    projects = visible
    if project_ids:
        wanted = set(project_ids)
        projects = [p for p in visible if p.id in wanted]
        if len(projects) != len(wanted):
            raise ForbiddenError(
                "Alguno de los proyectos no existe o no tienes acceso a él.", code="project_denied"
            )
    analyses = await analyze_projects(context, db, principal.tenant, projects)
    history = await load_history(db, [p.id for p in projects], before=context.today())
    return ChartSource(
        today=context.today(),
        slices=[ProjectSlice(p, analyses[p.id], history[p.id]) for p in projects],
        names=display_names(visible),
        kpis=await workspace_kpis(db, principal.tenant.id),
        calendar=WorkspaceSettings.of(principal.tenant).calendar(),
    )
