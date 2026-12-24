"""KPIs del espacio: los incluidos y los que crea cada equipo."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.context import AppContext
from app.intelligence.kpi.catalog import Kpi, build_kpi, builtin_kpis
from app.intelligence.kpi.formula import FormulaError
from app.intelligence.kpi.metrics import aggregate_metrics
from app.models import KpiDefinition, Project, ProjectSnapshot, Tenant
from app.services.projects import analyze_projects
from app.services.snapshots import load_history

log = structlog.get_logger(__name__)

CUSTOM_CATEGORY = "Personalizados"

# Métricas por semana, de más antigua a más reciente.
MetricHistory = list[tuple[str, Mapping[str, float | None]]]


def to_kpi(item: KpiDefinition) -> Kpi:
    raw: dict[str, Any] = {
        "key": item.key,
        "name": item.name,
        "category": CUSTOM_CATEGORY,
        "description": item.description,
        "formula": item.formula,
        "unit": item.unit,
        "direction": item.direction,
        "target": item.target,
        "thresholds": item.thresholds,
    }
    return build_kpi(raw, is_custom=True)


async def workspace_kpis(db: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Kpi]:
    """Catálogo completo del espacio, con los incluidos primero."""
    result = dict(builtin_kpis())
    rows = await db.scalars(
        select(KpiDefinition)
        .where(KpiDefinition.tenant_id == tenant_id)
        .order_by(KpiDefinition.created_at)
    )
    for row in rows:
        try:
            result[row.key] = to_kpi(row)
        except FormulaError:
            # Una métrica retirada del catálogo no puede tumbar todo el panel.
            log.warning("kpi.invalid_formula", kpi=str(row.id))
    return result


def has_mixed_currency(projects: Iterable[Project]) -> bool:
    return len({p.currency for p in projects}) > 1


def metric_history(snapshots: Sequence[ProjectSnapshot]) -> MetricHistory:
    return [(s.iso_week, s.metrics) for s in snapshots]


def combined_history(
    projects: Sequence[Project], history: Mapping[uuid.UUID, Sequence[ProjectSnapshot]]
) -> MetricHistory:
    """Métricas del conjunto por semana, solo donde hay datos de casi todos."""
    if len(projects) == 1:
        return metric_history(history.get(projects[0].id, ()))
    weeks: dict[str, list[Mapping[str, float | None]]] = {}
    for project in projects:
        for snapshot in history.get(project.id, ()):
            weeks.setdefault(snapshot.iso_week, []).append(snapshot.metrics)
    # Una semana con la mitad de los proyectos dibujaría una caída que no existió.
    # Los que empezaron después no cuentan: solo se exige a los que tienen historia.
    needed = max(1, round(0.8 * sum(1 for p in projects if history.get(p.id))))
    mixed = has_mixed_currency(projects)
    return [
        (week, aggregate_metrics(items, mixed_currency=mixed))
        for week, items in sorted(weeks.items())
        if len(items) >= needed
    ]


async def current_metrics(
    context: AppContext, db: AsyncSession, tenant: Tenant, projects: Sequence[Project]
) -> tuple[Mapping[str, float | None], MetricHistory]:
    """Métricas de hoy y su histórico, de un proyecto o de varios juntos."""
    analyses = await analyze_projects(context, db, tenant, projects)
    history = await load_history(db, [p.id for p in projects], before=context.today())
    past = combined_history(projects, history)
    if len(projects) == 1:
        return analyses[projects[0].id].metrics, past
    metrics = aggregate_metrics(
        [a.metrics for a in analyses.values()], mixed_currency=has_mixed_currency(projects)
    )
    return metrics, past
