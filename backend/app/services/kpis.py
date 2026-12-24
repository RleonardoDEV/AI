"""KPIs del espacio: los incluidos y los que crea cada equipo."""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.intelligence.kpi.catalog import Kpi, build_kpi, builtin_kpis
from app.intelligence.kpi.formula import FormulaError
from app.models import KpiDefinition

log = structlog.get_logger(__name__)

CUSTOM_CATEGORY = "Personalizados"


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
