"""Lo que el sistema calcula sobre un proyecto."""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from typing import Annotated, Literal

import anyio.to_thread
from fastapi import APIRouter, Query
from pydantic import Field
from sqlalchemy import select

from app.api.v1.common import (
    AlertOut,
    ApiModel,
    HealthOut,
    Input,
    KpiOut,
    kpi_outputs,
)
from app.api.v1.projects import ProjectSummaryOut, summaries
from app.auth.deps import CurrentUser, Principal
from app.authz.projects import require_project
from app.context import AppContext, Ctx, Db
from app.errors import InvalidError
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.attention import attention_items
from app.intelligence.kpi.catalog import builtin_kpis
from app.intelligence.kpi.evm import planned_curve
from app.intelligence.schedule.workload import PersonLoad, compute_workload
from app.intelligence.whatif.engine import Change, ScenarioError, simulate
from app.models import Alert, AlertStatus, Project
from app.schemas.domain import HealthDimension, HealthStatus, TaskStatus
from app.services.kpis import metric_history
from app.services.projects import analyze_project
from app.services.snapshots import load_history
from app.services.workspace import WorkspaceSettings

router = APIRouter(prefix="/projects/{project_id}", tags=["análisis"])


class AttentionOut(ApiModel):
    kind: str
    urgency: str
    title: str
    detail: str
    action: str
    ref_type: str
    ref_key: str
    owner: str | None


class MilestoneOut(ApiModel):
    key: str
    title: str
    planned: dt.date | None
    # Vacío si no tiene fecha ni se deduce de lo que va delante.
    projected: dt.date | None
    status: TaskStatus
    delay_probability: float | None
    p80: dt.date | None


class OverviewOut(ApiModel):
    summary: ProjectSummaryOut
    health: HealthOut
    kpis: list[KpiOut]
    attention: list[AttentionOut]
    milestones: list[MilestoneOut]
    alerts: list[AlertOut]


class ScheduledTaskOut(ApiModel):
    key: str
    title: str
    owner: str | None
    phase: str | None
    status: TaskStatus
    milestone: bool
    depends_on: list[str]
    planned_start: dt.date | None
    planned_end: dt.date | None
    # Lo que decía la línea base de referencia. Vacío si no la hay o no estaba en ella.
    baseline_start: dt.date | None
    baseline_end: dt.date | None
    start: dt.date
    # Cuándo empieza lo que queda: en algo bloqueado, no es hoy.
    resume: dt.date
    finish: dt.date
    progress_pct: float
    # status · declared · hours · elapsed · none: de dónde sale el avance.
    progress_source: str
    float_days: float
    critical: bool
    slip_days: int
    # Porcentaje de simulaciones en las que marcó la fecha final.
    criticality_pct: float | None
    # True = no tiene fechas ni se deducen de otra: start y finish son un supuesto.
    supposed: bool


class PlanIssueOut(ApiModel):
    kind: str
    task_key: str | None
    detail: str


class ReferenceOut(ApiModel):
    name: str
    taken_on: dt.date


class ScheduleOut(ApiModel):
    # Versión del plan. Cambia con cada modificación.
    revision: str
    as_of: dt.date
    reference: ReferenceOut | None
    committed_finish: dt.date | None
    projected_finish: dt.date | None
    slip_days: int | None
    tasks: list[ScheduledTaskOut]
    critical_path: list[str]
    issues: list[PlanIssueOut]
    assumptions: list[str]
    holidays: list[dt.date]


class CurvePointOut(ApiModel):
    date: dt.date
    planned: float | None = None
    earned: float | None = None
    actual: float | None = None


class CategoryOut(ApiModel):
    category: str
    planned: float
    actual: float


class FinanceOut(ApiModel):
    as_of: dt.date
    # currency = en dinero · hours = no hay presupuesto y se mide en horas.
    unit: Literal["currency", "hours"]
    currency: str | None
    bac: float
    # Vacío si ninguna tarea tiene fechas.
    pv: float | None
    ev: float
    ac: float
    spi: float | None
    cpi: float | None
    eac: float | None
    eac_variance_pct: float | None
    progress_is_declared: bool
    # Tareas sin horas estimadas: pesan una jornada por cada día que duran.
    tasks_without_hours: int
    planned_curve: list[CurvePointOut]
    actual_curve: list[CurvePointOut]
    by_category: list[CategoryOut]
    by_period: list[CategoryOut]


class FactorOut(ApiModel):
    key: str
    label: str
    points: float
    detail: str


class MilestoneForecastOut(ApiModel):
    key: str
    title: str
    planned: dt.date
    p50: dt.date
    p80: dt.date
    delay_probability: float


class DateBinOut(ApiModel):
    date: dt.date
    probability: float
    cumulative: float


class ForecastOut(ApiModel):
    model_id: str
    model_version: str
    features_hash: str
    iterations: int
    tolerance_workdays: int
    as_of: dt.date
    committed_end: dt.date
    delay_probability: float
    base_probability: float
    p10: dt.date
    p50: dt.date
    p80: dt.date
    p90: dt.date
    delay_days_p50: int
    delay_days_p80: int
    factors: list[FactorOut]
    milestones: list[MilestoneForecastOut]
    histogram: list[DateBinOut]
    assumptions: list[str]


class WeekLoadOut(ApiModel):
    start: dt.date
    hours: float
    capacity: float
    load_pct: float | None


class AbsenceOut(ApiModel):
    start: dt.date
    end: dt.date


class PersonLoadOut(ApiModel):
    name: str
    role: str | None
    allocation_pct: float | None
    key_resource: bool
    in_team: bool
    open_tasks: int
    remaining_hours: float
    peak_pct: float | None
    weeks: list[WeekLoadOut]
    absences: list[AbsenceOut]

    @classmethod
    def of(cls, person: PersonLoad) -> PersonLoadOut:
        return cls(
            name=person.name,
            role=person.role,
            allocation_pct=person.allocation_pct,
            key_resource=person.key_resource,
            in_team=person.in_team,
            open_tasks=person.open_tasks,
            remaining_hours=person.remaining_hours,
            peak_pct=person.peak_pct,
            weeks=[WeekLoadOut.model_validate(w) for w in person.weeks],
            absences=[AbsenceOut(start=a, end=b) for a, b in person.absences],
        )


class TrendPointOut(ApiModel):
    week: str
    date: dt.date
    health: HealthStatus
    dimensions: dict[HealthDimension, HealthStatus]
    metrics: dict[str, float | None]


class WhatIfIn(Input):
    changes: list[Change] = Field(min_length=1, max_length=12)


class ScenarioOut(ApiModel):
    projected_finish: dt.date | None
    committed_finish: dt.date | None
    slip_days: int | None
    delay_probability: float | None
    p50: dt.date | None
    p80: dt.date | None
    health: HealthStatus
    load_pct: float | None
    remaining_hours: float | None
    critical_path: list[str]
    histogram: list[DateBinOut]


class MovedTaskOut(ApiModel):
    key: str
    title: str
    before: dt.date
    after: dt.date
    days: int


class WhatIfOut(ApiModel):
    baseline: ScenarioOut
    scenario: ScenarioOut
    changes: list[str]
    assumptions: list[str]
    moved: list[MovedTaskOut]


async def load(
    project_id: uuid.UUID, principal: Principal, context: AppContext, db: Db
) -> tuple[Project, ProjectAnalysis]:
    project = await require_project(db, principal, project_id)
    return project, await analyze_project(context, db, principal.tenant, project)


def workload_of(
    analysis: ProjectAnalysis, settings: WorkspaceSettings, weeks: int = 10
) -> tuple[PersonLoad, ...]:
    return compute_workload(
        analysis.data,
        analysis.network,
        analysis.schedule,
        calendar=settings.calendar(),
        weeks=weeks,
    )


def milestones_of(analysis: ProjectAnalysis) -> list[MilestoneOut]:
    forecast = {m.key: m for m in analysis.forecast.milestones} if analysis.forecast else {}
    items = []
    for task in analysis.schedule.tasks:
        if not task.milestone:
            continue
        predicted = forecast.get(task.key)
        items.append(
            MilestoneOut(
                key=task.key,
                title=task.title,
                planned=task.planned_end,
                projected=None if task.supposed else task.finish,
                status=task.status,
                delay_probability=predicted.delay_probability if predicted else None,
                p80=predicted.p80 if predicted else None,
            )
        )
    return sorted(items, key=lambda m: (m.planned or m.projected or dt.date.max, m.key))


@router.get("/overview")
async def read_overview(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> OverviewOut:
    project, analysis = await load(project_id, principal, context, db)
    history = (await load_history(db, [project.id], before=context.today()))[project.id]
    alerts = await db.scalars(
        select(Alert)
        .where(Alert.project_id == project.id, Alert.status != AlertStatus.RESOLVED)
        .order_by(Alert.created_at.desc())
    )
    workload = workload_of(analysis, WorkspaceSettings.of(principal.tenant))
    [summary] = await summaries(context, db, principal, [project])
    return OverviewOut(
        summary=summary,
        health=HealthOut.of(analysis.health),
        kpis=kpi_outputs(list(builtin_kpis().values()), analysis.metrics, metric_history(history)),
        attention=[AttentionOut.model_validate(i) for i in attention_items(analysis, workload)],
        milestones=milestones_of(analysis),
        alerts=[AlertOut.of(a, code=project.code, name=project.name) for a in alerts],
    )


@router.get("/schedule")
async def read_schedule(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> ScheduleOut:
    project, analysis = await load(project_id, principal, context, db)
    schedule, reference = analysis.schedule, analysis.data.reference
    criticality = analysis.forecast.criticality if analysis.forecast else {}
    derived = {"criticality_pct", "depends_on", "baseline_start", "baseline_end"}
    tasks = []
    for task in schedule.tasks:
        share = criticality.get(task.key)
        fields = {
            name: getattr(task, name)
            for name in ScheduledTaskOut.model_fields
            if name not in derived
        }
        window = reference.dates.get(task.key) if reference else None
        tasks.append(
            ScheduledTaskOut(
                **fields,
                depends_on=list(task.depends_on),
                baseline_start=window[0] if window else None,
                baseline_end=window[1] if window else None,
                criticality_pct=round(100 * share, 1) if share is not None else None,
            )
        )
    return ScheduleOut(
        revision=project.revision,
        as_of=schedule.as_of,
        reference=ReferenceOut.model_validate(reference) if reference else None,
        committed_finish=schedule.committed_finish,
        projected_finish=schedule.projected_finish,
        slip_days=schedule.slip_calendar_days,
        tasks=tasks,
        critical_path=list(schedule.critical_path),
        issues=[PlanIssueOut.model_validate(i) for i in schedule.issues],
        assumptions=list(schedule.assumptions),
        holidays=list(WorkspaceSettings.of(principal.tenant).holidays),
    )


def _group(analysis: ProjectAnalysis, field: str, missing: str) -> list[CategoryOut]:
    totals: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in analysis.data.budget:
        bucket = totals[getattr(row, field) or missing]
        bucket[0] += row.planned_amount or 0
        bucket[1] += row.actual_amount or 0
    return [
        CategoryOut(category=name, planned=round(p, 2), actual=round(a, 2))
        for name, (p, a) in sorted(totals.items())
    ]


@router.get("/finance")
async def read_finance(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> FinanceOut | None:
    """Valor ganado. Vacío si el proyecto no tiene ni presupuesto ni horas que valorar."""
    project, analysis = await load(project_id, principal, context, db)
    evm = analysis.evm
    if evm is None or not evm.has_estimates:
        return None
    history = (await load_history(db, [project.id], before=context.today()))[project.id]
    earned_key, actual_key = (
        ("ev", "ac") if evm.unit == "currency" else ("earned_work", "actual_hours")
    )
    actual = [
        CurvePointOut(
            date=s.taken_on, earned=s.metrics.get(earned_key), actual=s.metrics.get(actual_key)
        )
        for s in history
        if s.metrics.get(earned_key) is not None
    ]
    actual.append(CurvePointOut(date=analysis.data.as_of, earned=evm.ev, actual=evm.ac))
    return FinanceOut(
        as_of=analysis.data.as_of,
        unit=evm.unit,
        currency=project.currency if evm.unit == "currency" else None,
        bac=evm.bac,
        pv=evm.pv,
        ev=evm.ev,
        ac=evm.ac,
        spi=evm.spi,
        cpi=evm.cpi,
        eac=evm.eac,
        eac_variance_pct=evm.eac_variance_pct,
        progress_is_declared=evm.progress_is_declared,
        tasks_without_hours=evm.tasks_without_hours,
        planned_curve=[
            CurvePointOut(date=p.date, planned=p.planned_value)
            for p in planned_curve(analysis.network, evm, [point.date for point in actual])
        ],
        actual_curve=actual,
        by_category=_group(analysis, "category", "Sin categoría"),
        by_period=_group(analysis, "period", "Sin periodo"),
    )


@router.get("/forecast")
async def read_forecast(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> ForecastOut | None:
    """Pronóstico de fechas. Vacío si no hay nada pendiente que simular."""
    _, analysis = await load(project_id, principal, context, db)
    return ForecastOut.model_validate(analysis.forecast) if analysis.forecast else None


@router.get("/team")
async def read_team(
    project_id: uuid.UUID,
    principal: CurrentUser,
    context: Ctx,
    db: Db,
    weeks: Annotated[int, Query(ge=2, le=26)] = 10,
) -> list[PersonLoadOut]:
    _, analysis = await load(project_id, principal, context, db)
    settings = WorkspaceSettings.of(principal.tenant)
    return [PersonLoadOut.of(p) for p in workload_of(analysis, settings, weeks)]


@router.get("/trends")
async def read_trends(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> list[TrendPointOut]:
    """Histórico semanal, con hoy como último punto."""
    project, analysis = await load(project_id, principal, context, db)
    history = (await load_history(db, [project.id], before=context.today()))[project.id]
    points = [
        TrendPointOut(
            week=s.iso_week,
            date=s.taken_on,
            health=HealthStatus(s.health.get("overall", "UNKNOWN")),
            dimensions=s.health.get("dimensions", {}),
            metrics=s.metrics,
        )
        for s in history
    ]
    points.append(
        TrendPointOut(
            week="hoy",
            date=analysis.data.as_of,
            health=analysis.health.overall,
            dimensions={d.dimension: d.status for d in analysis.health.dimensions},
            metrics=analysis.metrics,
        )
    )
    return points


def _scenario(analysis: ProjectAnalysis, load_pct: float | None) -> ScenarioOut:
    forecast, evm = analysis.forecast, analysis.evm
    return ScenarioOut(
        projected_finish=analysis.schedule.projected_finish,
        committed_finish=analysis.schedule.committed_finish,
        slip_days=analysis.schedule.slip_calendar_days,
        delay_probability=forecast.delay_probability if forecast else None,
        p50=forecast.p50 if forecast else None,
        p80=forecast.p80 if forecast else None,
        health=analysis.health.overall,
        load_pct=load_pct,
        remaining_hours=(
            round(evm.planned_work - evm.earned_work, 1) if evm and evm.has_estimates else None
        ),
        critical_path=list(analysis.schedule.critical_path),
        histogram=[DateBinOut.model_validate(b) for b in forecast.histogram] if forecast else [],
    )


@router.post("/whatif")
async def run_whatif(
    project_id: uuid.UUID, body: WhatIfIn, principal: CurrentUser, context: Ctx, db: Db
) -> WhatIfOut:
    """Simula cambios sobre una copia. No modifica el proyecto."""
    project, baseline = await load(project_id, principal, context, db)
    if not baseline.data.tasks:
        raise InvalidError("El proyecto no tiene tareas: no hay plan que simular.")
    settings = WorkspaceSettings.of(principal.tenant)
    try:
        result = await anyio.to_thread.run_sync(
            lambda: simulate(
                baseline,
                body.changes,
                seed_name=str(project.id),
                calendar=settings.calendar(),
                tolerance_workdays=settings.tolerance_workdays,
            )
        )
    except ScenarioError as exc:
        raise InvalidError(str(exc)) from exc
    moved = []
    for before in baseline.schedule.tasks:
        after = result.scenario.schedule.task(before.key)
        if after is None or before.supposed or after.supposed:
            continue
        if after.finish != before.finish:
            moved.append(
                MovedTaskOut(
                    key=before.key,
                    title=before.title,
                    before=before.finish,
                    after=after.finish,
                    days=(after.finish - before.finish).days,
                )
            )
    moved.sort(key=lambda m: (-abs(m.days), m.key))
    return WhatIfOut(
        baseline=_scenario(result.baseline, result.baseline_load),
        scenario=_scenario(result.scenario, result.scenario_load),
        changes=list(result.changes),
        assumptions=list(result.assumptions),
        moved=moved,
    )


@router.get("/summary")
async def read_summary(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> ProjectSummaryOut:
    project = await require_project(db, principal, project_id)
    return (await summaries(context, db, principal, [project]))[0]
