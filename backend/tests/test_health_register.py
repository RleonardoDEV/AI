"""Dimensiones de Health que salen del registro del proyecto."""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.intelligence.evidence import APP_SOURCES
from app.intelligence.health.engine import DimensionResult, compute_health
from app.schemas.domain import (
    BudgetRow,
    HealthDimension,
    HealthStatus,
    Level,
    RegisterKind,
    RegisterRow,
    RegisterStatus,
    TaskStatus,
)
from tests.factories import TODAY, day, project, task


def _item(number: int, kind: RegisterKind, **extra: Any) -> RegisterRow:
    return RegisterRow(
        item_id=f"{kind[0]}-{number}",
        kind=kind,
        title=extra.pop("title", f"Entrada {number}"),
        status=extra.pop("status", RegisterStatus.OPEN),
        **extra,
    )


def _dimension(
    name: HealthDimension, *items: RegisterRow, budget: tuple[BudgetRow, ...] = ()
) -> DimensionResult:
    result = compute_health(project((), register=items, budget=budget)).dimension(name)
    assert result is not None
    return result


def test_an_empty_register_is_green_but_no_register_is_unknown() -> None:
    names = (HealthDimension.SCOPE, HealthDimension.QUALITY, HealthDimension.CUSTOMER)
    empty = compute_health(project((), register=()))
    absent = compute_health(project(()))
    assert {empty.dimension(n).status for n in names} == {HealthStatus.GREEN}  # type: ignore
    assert {absent.dimension(n).status for n in names} == {HealthStatus.UNKNOWN}  # type: ignore


def test_quality_looks_at_severity_and_reopening() -> None:
    severe = [_item(i, RegisterKind.ISSUE, severity=Level.HIGH) for i in range(2)]
    result = _dimension(HealthDimension.QUALITY, *severe)
    assert result.status is HealthStatus.ORANGE
    assert "2 de severidad alta" in result.reasons[0].text

    fixed = _item(9, RegisterKind.ISSUE, status=RegisterStatus.RESOLVED, reopened=2)
    result = _dimension(HealthDimension.QUALITY, fixed)
    assert result.status is HealthStatus.RED
    assert "reabierto" in result.reasons[0].text


def test_scope_measures_approved_cost_against_the_budget() -> None:
    approved = _item(1, RegisterKind.CHANGE, status=RegisterStatus.RESOLVED, impact_cost=12_000)
    rejected = _item(2, RegisterKind.CHANGE, status=RegisterStatus.REJECTED, impact_cost=90_000)
    budget = (BudgetRow(item="Todo", planned_amount=100_000),)
    result = _dimension(HealthDimension.SCOPE, approved, rejected, budget=budget)
    assert result.status is HealthStatus.ORANGE
    assert "12,0 % del presupuesto" in result.reasons[0].text


def test_customer_measures_waiting_time() -> None:
    old = _item(
        1,
        RegisterKind.DECISION,
        title="Elegir proveedor",
        raised_on=TODAY - dt.timedelta(days=25),
        due_date=day(12, 10),
    )
    result = _dimension(HealthDimension.CUSTOMER, old)
    assert result.status is HealthStatus.ORANGE
    assert "«Elegir proveedor» espera decisión desde hace 25 días" in result.reasons[1].text


def test_known_block_date_beats_the_approximation() -> None:
    blocked = task(
        "T1", day(11, 2), day(12, 30), status=TaskStatus.BLOCKED, blocked_since=day(12, 21)
    )
    result = compute_health(project((blocked,))).dimension(HealthDimension.DEPENDENCIES)
    assert result is not None
    assert "lleva 3 días bloqueada" in result.reasons[1].text


def test_app_data_never_cites_an_excel_file() -> None:
    late = task("T1", day(12, 1), day(12, 4), critical=True)
    result = compute_health(project((late,), sources=APP_SOURCES))
    schedule = result.dimension(HealthDimension.SCHEDULE)
    assert schedule is not None
    assert {r.evidence.citation() for r in schedule.reasons} == {"Plan"}
    assert all(r.evidence.document is None for r in schedule.reasons)
