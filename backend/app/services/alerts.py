"""Gobierno de alertas: deduplicación, enfriamiento y silenciado (docs/05 §2).

El motor dice si hay señal. Aquí se decide si merece interrumpir a alguien.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import formatting as fmt
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.grading import plural
from app.intelligence.kpi.formula import evaluate
from app.intelligence.warning.engine import (
    Severity,
    WarningRule,
    WarningSignal,
    detect_warnings,
    load_config,
    warning_rules,
)
from app.models import Alert, AlertMute, AlertStatus, Project, ProjectSnapshot, utcnow
from app.services.snapshots import iso_week

LIVE_STATUSES = (AlertStatus.ACTIVE, AlertStatus.ACKNOWLEDGED)


def describe(signal: WarningSignal, currency: str | None) -> str:
    """Texto de la alerta. Todas las cifras salen de la señal."""
    unit = signal.rule.unit
    first, last = signal.series[0][1], signal.series[-1][1]
    verb = "ha subido" if last > first else "ha bajado"
    if signal.rule.label.startswith(("Las ", "Los ")):
        verb = verb.replace("ha ", "han ")
    weeks = plural(len(signal.series) - 1, "semana", "semanas")
    before, now = fmt.quantity(first, unit, currency), fmt.quantity(last, unit, currency)
    text = f"{signal.rule.label} {verb} {fmt.of(before)} {fmt.to(now)} en {weeks}."
    if signal.contributors:
        moves = "; ".join(
            f"{fmt.lower_first(c.label)} {fmt.of(fmt.quantity(c.before, c.unit, currency))} "
            f"{fmt.to(fmt.quantity(c.now, c.unit, currency))}"
            for c in signal.contributors[:3]
        )
        text += f" En el mismo periodo: {moves}."
    return text


def _payload(signal: WarningSignal) -> dict[str, Any]:
    return {
        "label": signal.rule.label,
        "unit": signal.rule.unit,
        "direction": signal.rule.direction,
        "series": [{"week": week, "value": value} for week, value in signal.series],
        "change": round(signal.change, 4),
        "slope": signal.slope,
        "contributors": [
            {
                "metric": c.metric,
                "label": c.label,
                "unit": c.unit,
                "before": c.before,
                "now": c.now,
            }
            for c in signal.contributors
        ],
    }


def _entry(action: str, at: dt.datetime | None = None, **extra: Any) -> dict[str, Any]:
    return {"at": (at or utcnow()).isoformat(), "action": action, **extra}


def add_history(alert: Alert, action: str, at: dt.datetime | None = None, **extra: Any) -> None:
    # Se reasigna la lista: SQLAlchemy no detecta cambios dentro de un JSON.
    alert.history = [*(alert.history or ()), _entry(action, at, **extra)]


def _is_calm(rule: WarningRule, analysis: ProjectAnalysis) -> bool:
    value = evaluate(rule.formula, analysis.metrics)
    return value is not None and value * rule.sign < rule.min_level * rule.sign


def _refresh(alert: Alert, signal: WarningSignal, currency: str | None) -> None:
    alert.severity = signal.severity
    alert.title = signal.rule.title
    alert.message = describe(signal, currency)
    alert.payload = _payload(signal)


def apply_signals(
    project: Project,
    analysis: ProjectAnalysis,
    signals: Mapping[str, WarningSignal],
    live: Mapping[str, Alert],
    *,
    muted: Collection[str] = (),
    week: str,
    now: dt.datetime,
) -> tuple[list[Alert], list[Alert]]:
    """Aplica las señales de la semana a las alertas vivas (la última de cada regla).

    Devuelve las alertas nuevas y las que merecen un aviso: las nuevas y las que suben
    de gravedad.
    """
    cooldown = dt.timedelta(days=int(load_config()["cooldown_days"]))
    created: list[Alert] = []
    escalated: list[Alert] = []
    for rule in warning_rules():
        signal, last = signals.get(rule.id), live.get(rule.id)
        if signal is None:
            if last is not None and _is_calm(rule, analysis):
                last.status = AlertStatus.RESOLVED
                add_history(last, "resolved", now, by="Sistema")
            continue
        if rule.id in muted:
            continue
        rises = last is not None and signal.severity.rank > Severity(last.severity).rank
        if last is not None and last.iso_week == week:
            if rises:
                _refresh(last, signal, project.currency)
                last.status = AlertStatus.ACTIVE
                add_history(last, "escalated", now, by="Sistema")
                escalated.append(last)
            continue
        if last is not None and now - last.created_at < cooldown and not rises:
            continue
        if last is not None:
            last.status = AlertStatus.RESOLVED
            add_history(last, "superseded", now, by="Sistema")
        alert = Alert(
            tenant_id=project.tenant_id,
            project_id=project.id,
            rule_id=rule.id,
            iso_week=week,
            status=AlertStatus.ACTIVE,
            created_at=now,
            history=[_entry("emitted", now, by="Sistema")],
        )
        _refresh(alert, signal, project.currency)
        created.append(alert)
    return created, [*created, *escalated]


async def evaluate_alerts(
    db: AsyncSession,
    project: Project,
    analysis: ProjectAnalysis,
    history: Sequence[ProjectSnapshot],
    today: dt.date,
) -> list[Alert]:
    """Actualiza las alertas del proyecto. Devuelve las nuevas y las que suben."""
    week = iso_week(today)
    points = [(s.iso_week, s.metrics) for s in history if s.iso_week != week]
    signals = {s.rule.id: s for s in detect_warnings([*points, (week, analysis.metrics)])}
    alerts = await db.scalars(
        select(Alert)
        .where(Alert.project_id == project.id, Alert.status.in_(LIVE_STATUSES))
        .order_by(Alert.created_at.desc())
    )
    latest: dict[str, Alert] = {}
    for alert in alerts:
        latest.setdefault(alert.rule_id, alert)
    muted = set(
        await db.scalars(
            select(AlertMute.rule_id).where(
                AlertMute.project_id == project.id, AlertMute.until >= today
            )
        )
    )
    created, raised = apply_signals(
        project, analysis, signals, latest, muted=muted, week=week, now=utcnow()
    )
    db.add_all(created)
    return raised
