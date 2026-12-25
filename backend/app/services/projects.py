"""Carga de proyectos desde la base y análisis con caché."""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from functools import partial
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.context import AppContext
from app.intelligence.analysis import ProjectAnalysis, analyze
from app.intelligence.evidence import APP_SOURCES, SourceRef
from app.intelligence.health.engine import ProjectData
from app.models import (
    BudgetEntry,
    Project,
    RegisterItem,
    Resource,
    Risk,
    Task,
    Tenant,
)
from app.schemas.domain import (
    BudgetRow,
    Level,
    RegisterKind,
    RegisterRow,
    RegisterStatus,
    ResourceRow,
    RiskRow,
    RiskStatus,
    TaskRow,
    TaskStatus,
)
from app.services.baselines import reference_plans
from app.services.workspace import WorkspaceSettings


def _level(value: str | None) -> Level | None:
    return Level(value) if value else None


def task_row(item: Task) -> TaskRow:
    return TaskRow(
        task_id=item.key,
        task=item.title,
        owner=item.owner,
        planned_start=item.planned_start,
        planned_end=item.planned_end,
        actual_start=item.actual_start,
        actual_end=item.actual_end,
        status=TaskStatus(item.status),
        estimated_hours=item.estimated_hours,
        actual_hours=item.actual_hours,
        milestone=item.milestone,
        depends_on=tuple(item.depends_on or ()),
        critical=item.critical,
        progress_pct=item.progress_pct,
        phase=item.phase,
        priority=_level(item.priority),
        blocked_since=item.blocked_since,
        blocked_reason=item.blocked_reason,
        effort_days=item.effort_days,
    )


def risk_row(item: Risk) -> RiskRow:
    return RiskRow(
        risk_id=item.key,
        description=item.description,
        category=item.category,
        probability=_level(item.probability),
        impact=_level(item.impact),
        owner=item.owner,
        status=RiskStatus(item.status),
        mitigation=item.mitigation,
        identified_on=item.identified_on,
        due_date=item.due_date,
    )


def resource_row(item: Resource) -> ResourceRow:
    return ResourceRow(
        resource=item.name,
        role=item.role,
        allocation_pct=item.allocation_pct,
        available_from=item.available_from,
        available_to=item.available_to,
        absence_days=item.absence_days,
        key_resource=item.key_resource,
        absences=tuple(
            (dt.date.fromisoformat(a["from"]), dt.date.fromisoformat(a["to"]))
            for a in item.absences or ()
        ),
    )


def budget_row(item: BudgetEntry) -> BudgetRow:
    return BudgetRow(
        item=item.item,
        category=item.category,
        planned_amount=item.planned_amount,
        actual_amount=item.actual_amount,
        currency=item.currency,
        period=item.period,
        planned_hours=item.planned_hours,
        actual_hours=item.actual_hours,
    )


def register_row(item: RegisterItem) -> RegisterRow:
    return RegisterRow(
        item_id=item.key,
        kind=RegisterKind(item.kind),
        title=item.title,
        status=RegisterStatus(item.status),
        severity=_level(item.severity),
        owner=item.owner,
        raised_on=item.raised_on,
        due_date=item.due_date,
        closed_on=item.closed_on,
        impact_days=item.impact_days,
        impact_cost=item.impact_cost,
        reopened=item.reopened,
        from_customer=item.from_customer,
    )


def _sources(project: Project) -> dict[str, SourceRef]:
    """Fuente de cada bloque. Lo importado de un fichero lo dice en la cita."""
    result = dict(APP_SOURCES)
    for name, origin in (project.sources or {}).items():
        if name not in result:
            continue
        result[name] = dataclasses.replace(
            result[name],
            sheet=f"{result[name].sheet} (importado de {origin['filename']})",
            modified_at=dt.datetime.fromisoformat(origin["at"]),
        )
    return result


_CHILDREN: tuple[tuple[str, Any, Callable[[Any], Any], tuple[Any, ...]], ...] = (
    ("tasks", Task, task_row, (Task.position, Task.key)),
    ("risks", Risk, risk_row, (Risk.key,)),
    ("resources", Resource, resource_row, (Resource.name,)),
    ("budget", BudgetEntry, budget_row, (BudgetEntry.period, BudgetEntry.item)),
    ("register", RegisterItem, register_row, (RegisterItem.key,)),
)


async def load_project_data(
    db: AsyncSession, projects: Sequence[Project], as_of: dt.date
) -> dict[uuid.UUID, ProjectData]:
    """Datos canónicos de varios proyectos, con una consulta por tabla."""
    if not projects:
        return {}
    ids = [p.id for p in projects]
    references = await reference_plans(db, ids)
    blocks: dict[uuid.UUID, dict[str, list[Any]]] = defaultdict(lambda: defaultdict(list))
    for name, model, convert, order in _CHILDREN:
        rows = await db.scalars(select(model).where(model.project_id.in_(ids)).order_by(*order))
        for row in rows:
            blocks[row.project_id][name].append(convert(row))

    result = {}
    for project in projects:
        block, reference = blocks[project.id], references.get(project.id)
        result[project.id] = ProjectData(
            project_name=project.name,
            as_of=as_of,
            tasks=tuple(block["tasks"]),
            risks=tuple(block["risks"]),
            resources=tuple(block["resources"]),
            budget=tuple(block["budget"]),
            register=tuple(block["register"]) if project.tracks_register else None,
            # Sin fecha comprometida, el compromiso es el plan que se dio por bueno.
            committed_end=project.target_end or (reference.end if reference else None),
            reference=reference,
            unreliable_sources=frozenset(project.unreliable_sources or ()),
            sources=_sources(project),
        )
    return result


async def analyze_projects(
    context: AppContext, db: AsyncSession, tenant: Tenant, projects: Sequence[Project]
) -> dict[uuid.UUID, ProjectAnalysis]:
    """Análisis de hoy de cada proyecto. Solo recalcula los que han cambiado."""
    settings = WorkspaceSettings.of(tenant)
    today = context.today()
    keys = {p.id: ("analysis", p.id, p.revision, today, settings) for p in projects}
    ready = {p.id: context.cache.peek(keys[p.id]) for p in projects}
    missing = [p for p in projects if ready[p.id] is None]
    data = await load_project_data(db, missing, today)

    async def _result(project: Project) -> ProjectAnalysis:
        pending = ready[project.id]
        if pending is not None:
            done: ProjectAnalysis = await asyncio.shield(pending)
            return done
        # La semilla es el identificador: el mismo plan da siempre el mismo número.
        compute = partial(
            analyze,
            data[project.id],
            seed_name=str(project.id),
            calendar=settings.calendar(),
            tolerance_workdays=settings.tolerance_workdays,
        )
        return await context.cache.get(keys[project.id], compute)

    results = await asyncio.gather(*(_result(p) for p in projects))
    return {p.id: r for p, r in zip(projects, results, strict=True)}


async def analyze_project(
    context: AppContext, db: AsyncSession, tenant: Tenant, project: Project
) -> ProjectAnalysis:
    return (await analyze_projects(context, db, tenant, [project]))[project.id]
