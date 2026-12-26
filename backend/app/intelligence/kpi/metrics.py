"""Métricas base de un proyecto y su agregación a cartera."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from statistics import fmean
from typing import Literal

import yaml

from app.intelligence.health.engine import ProjectData
from app.intelligence.kpi.evm import EvmResult
from app.intelligence.prediction.delay import DelayForecast
from app.schemas.domain import (
    Level,
    RegisterKind,
    RegisterStatus,
    RiskStatus,
    TaskRow,
    TaskStatus,
)

METRICS_PATH = Path(__file__).parent / "metrics.yaml"

Metrics = dict[str, float | None]
Aggregation = Literal["sum", "max", "mean"]


@dataclass(frozen=True, slots=True)
class MetricDef:
    key: str
    label: str
    unit: str
    agg: Aggregation
    group: str


@lru_cache(maxsize=1)
def metric_catalog() -> dict[str, MetricDef]:
    raw = yaml.safe_load(METRICS_PATH.read_text(encoding="utf-8"))
    return {key: MetricDef(key=key, **spec) for key, spec in raw["metrics"].items()}


def _mean(values: Sequence[float]) -> float | None:
    return round(fmean(values), 2) if values else None


def _days(start: dt.date | None, end: dt.date | None) -> int | None:
    return (end - start).days if start is not None and end is not None else None


def _task_metrics(tasks: Sequence[TaskRow], as_of: dt.date) -> Metrics:
    if not tasks:
        # Sin plan no hay "0 tareas vencidas": no se sabe.
        return {}
    active = [t for t in tasks if t.status is not TaskStatus.CANCELLED]
    work = [t for t in active if not t.milestone]
    opened = [t for t in work if t.is_open]
    done = [t for t in work if t.status is TaskStatus.DONE]
    overdue = [t for t in opened if t.days_late(as_of) > 0]
    blocked = [t for t in opened if t.status is TaskStatus.BLOCKED]
    measurable = [t for t in done if t.actual_end and t.planned_end]
    on_time = [t for t in measurable if t.days_late(as_of) == 0]
    milestones = [t for t in active if t.milestone]
    reached = [m for m in milestones if m.status is TaskStatus.DONE]
    cycle = [d + 1 for t in done if (d := _days(t.actual_start, t.actual_end)) is not None]
    ages = [d for t in blocked if (d := _days(t.blocked_since, as_of)) is not None]
    recent = as_of - dt.timedelta(days=28)
    soon = as_of + dt.timedelta(days=7)
    return {
        "tasks_total": len(work),
        "tasks_done": len(done),
        "tasks_open": len(opened),
        "tasks_in_progress": sum(t.status is TaskStatus.IN_PROGRESS for t in opened),
        "tasks_blocked": len(blocked),
        "tasks_overdue": len(overdue),
        "tasks_overdue_critical": sum(t.critical for t in overdue),
        "tasks_due_7d": sum(bool(t.planned_end and as_of <= t.planned_end <= soon) for t in opened),
        "tasks_unassigned": sum(not t.owner for t in opened),
        "done_on_time": len(on_time),
        "done_late": len(measurable) - len(on_time),
        "done_last_28d": sum(bool(t.actual_end and t.actual_end > recent) for t in done),
        "cycle_time_days": _mean(cycle),
        "oldest_block_days": max(ages, default=None if blocked else 0),
        "milestones_total": len(milestones),
        "milestones_done": len(reached),
        "milestones_on_time": sum(m.days_late(as_of) == 0 for m in reached),
        "milestones_overdue": sum(m.is_open and m.days_late(as_of) > 0 for m in milestones),
        "estimated_hours": sum(t.estimated_hours or 0 for t in active),
        "actual_hours": sum(t.actual_hours or 0 for t in active),
    }


def _register_metrics(data: ProjectData) -> Metrics:
    if data.register is None:
        return {}
    issues = [r for r in data.register if r.kind is RegisterKind.ISSUE]
    changes = [r for r in data.register if r.kind is RegisterKind.CHANGE]
    decisions = [r for r in data.register if r.kind is RegisterKind.DECISION and r.is_open]
    closed = [
        d for i in issues if not i.is_open and (d := _days(i.raised_on, i.closed_on)) is not None
    ]
    return {
        "issues_total": len(issues),
        "issues_open": sum(i.is_open for i in issues),
        "issues_high": sum(i.is_open and i.severity is Level.HIGH for i in issues),
        "issues_reopened": sum(i.reopened > 0 for i in issues),
        "issue_resolution_days": _mean(closed),
        "changes_open": sum(c.is_open for c in changes),
        "changes_approved_cost": sum(
            c.impact_cost or 0 for c in changes if c.status is RegisterStatus.RESOLVED
        ),
        "decisions_pending": len(decisions),
        "decisions_overdue": sum(bool(d.due_date and d.due_date < data.as_of) for d in decisions),
        "oldest_decision_days": max((d.age_days(data.as_of) or 0 for d in decisions), default=0),
    }


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def compute_metrics(
    data: ProjectData, evm: EvmResult | None, forecast: DelayForecast | None
) -> Metrics:
    """Todas las métricas del catálogo. None = no hay dato, nunca un cero."""
    risks = [r for r in data.risks if r.is_open]
    allocations = [r.allocation_pct for r in data.resources if r.allocation_pct is not None]
    values: Metrics = dict.fromkeys(metric_catalog(), None)
    values.update(_task_metrics(data.tasks, data.as_of))
    values.update(_register_metrics(data))
    if evm is not None:
        values.update(
            planned_work=evm.planned_work,
            earned_work=round(evm.earned_work, 2),
            scheduled_work=_rounded(evm.scheduled_work),
        )
        if evm.unit == "currency":
            values.update(
                bac=evm.bac, pv=_rounded(evm.pv), ev=round(evm.ev, 2), ac=round(evm.ac, 2)
            )
    values.update(
        risks_open=len(risks),
        risks_high=sum(r.severity_score >= 6 for r in risks),
        risks_unmitigated=sum(
            not r.mitigation and r.status is not RiskStatus.MITIGATING for r in risks
        ),
        risk_exposure=sum(r.severity_score for r in risks),
        team_size=len(data.resources),
        avg_allocation_pct=_mean(allocations),
        overallocated_people=sum(a > 100 for a in allocations),
    )
    estimated = values["estimated_hours"]
    if data.reference is not None and data.reference.hours and estimated is not None:
        values.update(
            baseline_hours=data.reference.hours,
            scope_added_hours=estimated - data.reference.hours,
        )
    if forecast is not None:
        upcoming = forecast.next_milestone
        values.update(
            delay_probability=forecast.delay_probability,
            milestone_delay_probability=upcoming.delay_probability if upcoming else None,
            forecast_slip_p50=forecast.delay_days_p50,
            forecast_slip_p80=forecast.delay_days_p80,
        )
    return {k: float(v) if v is not None else None for k, v in values.items()}


def aggregate_metrics(
    items: Sequence[Mapping[str, float | None]], *, mixed_currency: bool = False
) -> Metrics:
    """Combina proyectos según `agg`. Los que no tienen dato no cuentan.

    Con monedas distintas, los importes quedan sin valor: sumar euros y dólares
    daría una cifra sin sentido.
    """
    result: Metrics = {}
    for key, definition in metric_catalog().items():
        known = [v for m in items if (v := m.get(key)) is not None]
        if not known or (mixed_currency and definition.unit == "currency"):
            result[key] = None
        elif definition.agg == "sum":
            result[key] = round(sum(known), 2)
        elif definition.agg == "max":
            result[key] = max(known)
        else:
            result[key] = round(fmean(known), 2)
    return result
