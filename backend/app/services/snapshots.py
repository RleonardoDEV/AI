"""Fotos semanales: la memoria del sistema (ADR-007).

Sin histórico no hay tendencia, ni alerta temprana, ni informe que compare.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.prediction.delay import load_model
from app.models import Project, ProjectSnapshot


def iso_week(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def health_payload(analysis: ProjectAnalysis) -> dict[str, Any]:
    return {
        "overall": analysis.health.overall.value,
        "dimensions": {d.dimension.value: d.status.value for d in analysis.health.dimensions},
    }


def build_snapshot(project: Project, analysis: ProjectAnalysis, day: dt.date) -> ProjectSnapshot:
    model = load_model()
    return ProjectSnapshot(
        tenant_id=project.tenant_id,
        project_id=project.id,
        iso_week=iso_week(day),
        taken_on=day,
        metrics=dict(analysis.metrics),
        health=health_payload(analysis),
        versions={
            "health_rules": analysis.health.rules_version,
            "delay_model": f"{model['id']} {model['version']}",
        },
    )


async def load_history(
    db: AsyncSession, project_ids: Collection[uuid.UUID], *, before: dt.date
) -> dict[uuid.UUID, list[ProjectSnapshot]]:
    """Semanas cerradas de cada proyecto, de más antigua a más reciente.

    La semana en curso se excluye: su valor es el de hoy, no el del lunes.
    """
    history: dict[uuid.UUID, list[ProjectSnapshot]] = defaultdict(list)
    if not project_ids:
        return history
    monday = before - dt.timedelta(days=before.weekday())
    rows = await db.scalars(
        select(ProjectSnapshot)
        .where(ProjectSnapshot.project_id.in_(project_ids), ProjectSnapshot.taken_on < monday)
        .order_by(ProjectSnapshot.taken_on)
    )
    for row in rows:
        history[row.project_id].append(row)
    return history


async def ensure_snapshot(
    db: AsyncSession, project: Project, analysis: ProjectAnalysis, day: dt.date
) -> bool:
    """Guarda la foto de la semana si todavía no existe. Nunca la reescribe."""
    exists = await db.scalar(
        select(ProjectSnapshot.id).where(
            ProjectSnapshot.project_id == project.id, ProjectSnapshot.iso_week == iso_week(day)
        )
    )
    if exists is not None:
        return False
    db.add(build_snapshot(project, analysis, day))
    return True
