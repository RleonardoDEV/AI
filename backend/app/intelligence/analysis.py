"""Análisis completo de un proyecto. Función pura: mismos datos, mismo resultado."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from app.intelligence.evidence import EvidenceLedger
from app.intelligence.health.engine import HealthResult, ProjectData, compute_health
from app.intelligence.kpi.evm import EvmResult, compute_evm
from app.intelligence.kpi.metrics import Metrics, compute_metrics
from app.intelligence.prediction.delay import DelayForecast, forecast_delay
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.network import Adjustments, Network, build_network
from app.intelligence.schedule.planner import ScheduleResult, plan_schedule


@dataclass(frozen=True, slots=True)
class ProjectAnalysis:
    data: ProjectData
    network: Network
    schedule: ScheduleResult
    evm: EvmResult | None
    forecast: DelayForecast | None
    health: HealthResult
    metrics: Metrics
    ledger: EvidenceLedger


def analyze(
    data: ProjectData,
    *,
    seed_name: str,
    calendar: WorkCalendar | None = None,
    iterations: int | None = None,
    tolerance_workdays: int | None = None,
    adjustments: Adjustments | None = None,
) -> ProjectAnalysis:
    network = build_network(
        data.tasks,
        data.as_of,
        resources=data.resources,
        calendar=calendar,
        adjustments=adjustments,
        reference=data.reference.dates if data.reference else None,
    )
    schedule = plan_schedule(
        data.tasks, data.as_of, committed_end=data.committed_end, network=network
    )
    evm = compute_evm(network, data.budget)
    forecast = forecast_delay(
        network,
        data.risks,
        committed_end=schedule.committed_finish,
        seed_name=seed_name,
        iterations=iterations,
        tolerance_workdays=tolerance_workdays,
    )
    # La proyección de coste solo cuenta para Health si el avance es declarado:
    # proyectar sobre un avance estimado sería apilar dos suposiciones.
    if evm is not None and evm.unit == "currency" and evm.progress_is_declared:
        data = dataclasses.replace(data, eac_variance_pct=evm.eac_variance_pct)
    data = dataclasses.replace(data, projected_slip_days=schedule.slip_calendar_days)
    ledger = EvidenceLedger()
    health = compute_health(data, ledger)
    return ProjectAnalysis(
        data=data,
        network=network,
        schedule=schedule,
        evm=evm,
        forecast=forecast,
        health=health,
        metrics=compute_metrics(data, evm, forecast),
        ledger=ledger,
    )
