"""Filas de cada conjunto de datos, a partir del análisis de cada proyecto."""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.workload import compute_workload
from app.models import Project, ProjectSnapshot
from app.schemas.domain import RegisterKind, TaskStatus

Row = dict[str, Any]

# Claves internas: todas las métricas, para evaluar KPIs sobre un grupo, y la
# moneda del proyecto, para no sumar importes de monedas distintas.
METRICS = "_metrics"
CURRENCY = "_currency"


@dataclass(frozen=True, slots=True)
class ProjectSlice:
    project: Project
    analysis: ProjectAnalysis
    history: Sequence[ProjectSnapshot] = ()


@dataclass(frozen=True)
class ChartSource:
    """Proyectos visibles para quien pregunta. Nada más entra en el cálculo."""

    today: dt.date
    slices: Sequence[ProjectSlice]
    # Nombre de cada proyecto visible, aunque el gráfico solo use algunos.
    names: Mapping[uuid.UUID, str]
    kpis: Mapping[str, Kpi] = field(default_factory=dict)
    calendar: WorkCalendar = field(default_factory=WorkCalendar)

    @property
    def currencies(self) -> set[str]:
        return {s.project.currency for s in self.slices}


def display_names(projects: Iterable[Project]) -> dict[uuid.UUID, str]:
    """Nombre único por proyecto: dos iguales no pueden fundirse en una barra."""
    items = list(projects)
    repeated = Counter(p.name for p in items)
    return {p.id: p.name if repeated[p.name] == 1 else f"{p.name} ({p.code})" for p in items}


def _days(start: dt.date | None, end: dt.date) -> int | None:
    return max(0, (end - start).days) if start is not None else None


def _tasks(item: ProjectSlice, source: ChartSource, *, milestones: bool) -> Iterator[Row]:
    analysis, today = item.analysis, source.today
    planned = {t.key: t for t in analysis.schedule.tasks}
    progress = {n.key: n for n in analysis.network.nodes}
    upcoming = analysis.forecast.milestones if analysis.forecast else ()
    chances = {m.key: m.delay_probability for m in upcoming}
    for task in analysis.data.tasks:
        if task.milestone is not milestones:
            continue
        scheduled, node = planned.get(task.task_id), progress.get(task.task_id)
        done = node.progress if node else 0.0
        has_dates = bool(task.planned_start or task.planned_end)
        estimated = task.estimated_hours
        yield {
            "title": task.task,
            "key": task.task_id,
            "owner": task.owner,
            "phase": task.phase,
            "status": task.status.value,
            "priority": task.priority.value if task.priority else None,
            "open": task.is_open,
            "overdue": task.is_open and task.days_late(today) > 0,
            "critical": task.critical,
            "on_critical_path": bool(scheduled and scheduled.critical),
            "planned_start": task.planned_start,
            "planned_end": task.planned_end,
            "actual_start": task.actual_start,
            "actual_end": task.actual_end,
            "forecast_end": (scheduled.finish if scheduled and not scheduled.supposed else None),
            "estimated_hours": estimated,
            "actual_hours": task.actual_hours,
            "remaining_hours": (
                round(estimated * (1 - done), 1) if estimated and task.is_open else None
            ),
            "progress_pct": round(100 * done, 1),
            "delay_days": task.days_late(today),
            "slip_days": scheduled.slip_days if scheduled and has_dates else None,
            "float_days": scheduled.float_days if scheduled and task.is_open else None,
            "blocked_days": (
                _days(task.blocked_since, today) if task.status is TaskStatus.BLOCKED else None
            ),
            "blocked_reason": task.blocked_reason,
            "delay_probability": chances.get(task.task_id),
        }


def _work(item: ProjectSlice, source: ChartSource) -> Iterator[Row]:
    return _tasks(item, source, milestones=False)


def _milestones(item: ProjectSlice, source: ChartSource) -> Iterator[Row]:
    return _tasks(item, source, milestones=True)


def _risks(item: ProjectSlice, source: ChartSource) -> Iterator[Row]:
    for risk in item.analysis.data.risks:
        yield {
            "title": risk.description,
            "key": risk.risk_id,
            "category": risk.category,
            "probability": risk.probability.value if risk.probability else None,
            "impact": risk.impact.value if risk.impact else None,
            "owner": risk.owner,
            "status": risk.status.value,
            "mitigated": bool(risk.mitigation),
            "identified_on": risk.identified_on,
            "due_date": risk.due_date,
            "exposure": risk.severity_score,
            "age_days": _days(risk.identified_on, source.today) if risk.is_open else None,
        }


def _register(kind: RegisterKind) -> Callable[[ProjectSlice, ChartSource], Iterator[Row]]:
    def rows(item: ProjectSlice, source: ChartSource) -> Iterator[Row]:
        for entry in item.analysis.data.register or ():
            if entry.kind is not kind:
                continue
            is_late = bool(entry.due_date and entry.due_date < source.today)
            yield {
                "title": entry.title,
                "key": entry.item_id,
                "status": entry.status.value,
                "severity": entry.severity.value if entry.severity else None,
                "open": entry.is_open,
                "overdue": entry.is_open and is_late,
                "from_customer": entry.from_customer,
                "owner": entry.owner,
                "raised_on": entry.raised_on,
                "due_date": entry.due_date,
                "closed_on": entry.closed_on,
                "age_days": entry.age_days(source.today),
                "impact_days": entry.impact_days,
                "impact_cost": entry.impact_cost,
            }

    return rows


def _month(period: str | None) -> dt.date | None:
    """«2026-03» → 1 de marzo. Un periodo escrito de otra forma queda sin fecha."""
    try:
        return dt.date.fromisoformat(f"{(period or '')[:7]}-01")
    except ValueError:
        return None


def _budget(item: ProjectSlice, _source: ChartSource) -> Iterator[Row]:
    for entry in item.analysis.data.budget:
        planned, actual = entry.planned_amount, entry.actual_amount
        yield {
            "title": entry.item,
            "category": entry.category,
            "period": _month(entry.period),
            "planned_amount": planned,
            "actual_amount": actual,
            "variance_amount": (
                actual - planned if actual is not None and planned is not None else None
            ),
        }


def _people(item: ProjectSlice, source: ChartSource) -> Iterator[Row]:
    analysis = item.analysis
    loads = compute_workload(
        analysis.data, analysis.network, analysis.schedule, calendar=source.calendar, weeks=4
    )
    window = [source.today + dt.timedelta(days=i) for i in range(28)]
    for load in loads:
        absent = sum(
            source.calendar.is_workday(day) and any(a <= day <= b for a, b in load.absences)
            for day in window
        )
        yield {
            "title": load.name,
            "role": load.role,
            "key_resource": load.key_resource,
            "allocation_pct": load.allocation_pct,
            "open_tasks": load.open_tasks,
            "remaining_hours": load.remaining_hours,
            "absent_days": absent,
        }


def _workload(item: ProjectSlice, source: ChartSource) -> Iterator[Row]:
    analysis = item.analysis
    for load in compute_workload(
        analysis.data, analysis.network, analysis.schedule, calendar=source.calendar, weeks=10
    ):
        for week in load.weeks:
            yield {
                "title": load.name,
                "role": load.role,
                "week": week.start,
                "hours": week.hours,
                "capacity": week.capacity,
            }


def _current(item: ProjectSlice, _source: ChartSource) -> Iterator[Row]:
    metrics = item.analysis.metrics
    yield {**metrics, "health": item.analysis.health.overall.value, METRICS: metrics}


def _history(item: ProjectSlice, source: ChartSource) -> Iterator[Row]:
    for snapshot in item.history:
        yield {
            **snapshot.metrics,
            "date": snapshot.taken_on,
            "health": snapshot.health.get("overall"),
            METRICS: snapshot.metrics,
        }
    yield {**next(_current(item, source)), "date": source.today}


_BUILDERS: dict[str, Callable[[ProjectSlice, ChartSource], Iterable[Row]]] = {
    "tasks": _work,
    "milestones": _milestones,
    "risks": _risks,
    "issues": _register(RegisterKind.ISSUE),
    "changes": _register(RegisterKind.CHANGE),
    "decisions": _register(RegisterKind.DECISION),
    "budget": _budget,
    "people": _people,
    "workload": _workload,
    "projects": _current,
    "history": _history,
}


def build_rows(dataset: str, source: ChartSource) -> list[Row]:
    result: list[Row] = []
    for item in source.slices:
        project = item.project
        common = {
            "project": source.names[project.id],
            "client": project.client,
            "program": project.category,
            "manager": project.manager,
            CURRENCY: project.currency,
        }
        result.extend({**common, **row} for row in _BUILDERS[dataset](item, source))
    return result
