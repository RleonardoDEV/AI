"""Gobierno de alertas: deduplicación, enfriamiento y silenciado (docs/05 §3).

El motor dice si hay señal. Aquí se decide si merece interrumpir a alguien.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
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

_LIVE = (AlertStatus.ACTIVE, AlertStatus.ACKNOWLEDGED)


def describe(signal: WarningSignal, currency: str | None) -> str:
    """Texto de la alerta. Todas las cifras salen de la señal."""
    unit = signal.rule.unit
    first, last = signal.series[0][1], signal.series[-1][1]
    verb = "ha subido" if last > first else "ha bajado"
    if signal.rule.label.startswith(("Las ", "Los ")):
        verb = verb.replace("ha ", "han ")
    weeks = plural(len(signal.series) - 1, "semana", "semanas")
    text = (
        f"{signal.rule.label} {verb} de {fmt.quantity(first, unit, currency)} "
        f"a {fmt.quantity(last, unit, currency)} en {weeks}."
    )
    if signal.contributors:
        moves = "; ".join(
            f"{c.label.lower()} de {fmt.quantity(c.before, c.unit, currency)} "
            f"a {fmt.quantity(c.now, c.unit, currency)}"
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


def _entry(action: str, **extra: Any) -> dict[str, Any]:
    return {"at": utcnow().isoformat(), "action": action, **extra}


def add_history(alert: Alert, action: str, **extra: Any) -> None:
    # Se reasigna la lista: SQLAlchemy no detecta cambios dentro de un JSON.
    alert.history = [*(alert.history or ()), _entry(action, **extra)]


def _is_calm(rule: WarningRule, analysis: ProjectAnalysis) -> bool:
    value = evaluate(rule.formula, analysis.metrics)
    return value is not None and value * rule.sign < rule.min_level * rule.sign


def _refresh(alert: Alert, signal: WarningSignal, currency: str | None) -> None:
    alert.severity = signal.severity
    alert.title = signal.rule.title
    alert.message = describe(signal, currency)
    alert.payload = _payload(signal)


async def evaluate_alerts(
    db: AsyncSession,
    project: Project,
    analysis: ProjectAnalysis,
    history: Sequence[ProjectSnapshot],
    today: dt.date,
) -> int:
    """Actualiza las alertas del proyecto. Devuelve cuántas son nuevas o suben."""
    week = iso_week(today)
    points = [(s.iso_week, s.metrics) for s in history if s.iso_week != week]
    signals = {s.rule.id: s for s in detect_warnings([*points, (week, analysis.metrics)])}
    alerts = (
        await db.scalars(
            select(Alert)
            .where(Alert.project_id == project.id, Alert.status.in_(_LIVE))
            .order_by(Alert.created_at.desc())
        )
    ).all()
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
    cooldown = dt.timedelta(days=int(load_config()["cooldown_days"]))
    changed = 0
    for rule in warning_rules():
        signal, last = signals.get(rule.id), latest.get(rule.id)
        if signal is None:
            if last is not None and _is_calm(rule, analysis):
                last.status = AlertStatus.RESOLVED
                add_history(last, "resolved", by="Sistema")
            continue
        if rule.id in muted:
            continue
        rises = last is not None and signal.severity.rank > Severity(last.severity).rank
        if last is not None and last.iso_week == week:
            if rises:
                _refresh(last, signal, project.currency)
                last.status = AlertStatus.ACTIVE
                add_history(last, "escalated", by="Sistema")
                changed += 1
            continue
        if last is not None and utcnow() - last.created_at < cooldown and not rises:
            continue
        if last is not None:
            last.status = AlertStatus.RESOLVED
            add_history(last, "superseded", by="Sistema")
        alert = Alert(
            tenant_id=project.tenant_id,
            project_id=project.id,
            rule_id=rule.id,
            iso_week=week,
            status=AlertStatus.ACTIVE,
            history=[_entry("emitted", by="Sistema")],
        )
        _refresh(alert, signal, project.currency)
        db.add(alert)
        changed += 1
    return changed
