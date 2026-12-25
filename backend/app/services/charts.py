"""Datos de los gráficos, siempre limitados a lo que cada persona puede ver."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.authz.projects import choose_projects, list_projects
from app.charts.rows import ChartSource, ProjectSlice, display_names
from app.context import AppContext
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
    projects = await choose_projects(db, principal, project_ids or ())
    analyses = await analyze_projects(context, db, principal.tenant, projects)
    history = await load_history(db, [p.id for p in projects], before=context.today())
    return ChartSource(
        today=context.today(),
        slices=[ProjectSlice(p, analyses[p.id], history[p.id]) for p in projects],
        # Dos con el mismo nombre se distinguen siempre igual, se pidan los dos o uno.
        names=display_names({*projects, *await list_projects(db, principal)}),
        kpis=await workspace_kpis(db, principal.tenant.id),
        calendar=WorkspaceSettings.of(principal.tenant).calendar(),
    )
