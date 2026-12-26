"""KPIs del espacio: los incluidos y los que crea cada equipo."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.context import AppContext
from app.intelligence.kpi.catalog import Kpi, build_kpi, builtin_kpis
from app.intelligence.kpi.formula import FormulaError
from app.intelligence.kpi.history import comparable_weeks
from app.intelligence.kpi.metrics import aggregate_metrics
from app.models import KpiDefinition, Project, ProjectSnapshot, Tenant
from app.services.projects import analyze_projects
from app.services.snapshots import load_history

log = structlog.get_logger(__name__)

CUSTOM_CATEGORY = "Personalizados"

# Métricas por semana, de más antigua a más reciente.
MetricHistory = list[tuple[str, Mapping[str, float | None]]]


@dataclass(frozen=True, slots=True)
class Figures:
    """Lo que miden unos proyectos juntos: hoy y cada semana cerrada."""

    now: Mapping[str, float | None]
    past: MetricHistory
    # Lo de hoy, solo de los que ya estaban la última semana: con uno recién creado, la
    # diferencia entre hoy y entonces no diría si los demás van mejor o peor.
    same: Mapping[str, float | None]
    # Cuántos proyectos había en cada una de esas semanas.
    counts: tuple[int, ...] = ()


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


# Lo que medía cada proyecto en cada semana.
_Weeks = list[tuple[str, dict[uuid.UUID, Mapping[str, float | None]]]]


def _by_week(
    projects: Sequence[Project], history: Mapping[uuid.UUID, Sequence[ProjectSnapshot]]
) -> _Weeks:
    """Solo las semanas que se pueden comparar entre sí."""
    weeks: dict[str, dict[uuid.UUID, Mapping[str, float | None]]] = {}
    for project in projects:
        for snapshot in history.get(project.id, ()):
            weeks.setdefault(snapshot.iso_week, {})[project.id] = snapshot.metrics
    found = sorted(weeks.items())
    whole = comparable_weeks([*(len(items) for _, items in found), len(projects)])[:-1]
    return [week for week, is_whole in zip(found, whole, strict=True) if is_whole]


def _together(weeks: _Weeks, *, mixed_currency: bool) -> MetricHistory:
    return [
        (week, aggregate_metrics(list(items.values()), mixed_currency=mixed_currency))
        for week, items in weeks
    ]


def combined_history(
    projects: Sequence[Project], history: Mapping[uuid.UUID, Sequence[ProjectSnapshot]]
) -> MetricHistory:
    """Métricas del conjunto en cada semana comparable."""
    return _together(_by_week(projects, history), mixed_currency=has_mixed_currency(projects))


async def current_metrics(
    context: AppContext, db: AsyncSession, tenant: Tenant, projects: Sequence[Project]
) -> Figures:
    """Métricas de hoy y su histórico, de un proyecto o de varios juntos."""
    analyses = await analyze_projects(context, db, tenant, projects)
    history = await load_history(db, [p.id for p in projects], before=context.today())
    if len(projects) == 1:
        metrics = analyses[projects[0].id].metrics
        return Figures(metrics, metric_history(history[projects[0].id]), metrics)
    mixed = has_mixed_currency(projects)
    now = aggregate_metrics([a.metrics for a in analyses.values()], mixed_currency=mixed)
    weeks = _by_week(projects, history)
    last = weeks[-1][1] if weeks else {}
    before = [analyses[p.id].metrics for p in projects if p.id in last]
    return Figures(
        now,
        _together(weeks, mixed_currency=mixed),
        now if len(before) == len(projects) else aggregate_metrics(before, mixed_currency=mixed),
        tuple(len(items) for _, items in weeks),
    )
