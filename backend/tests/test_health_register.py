"""Dimensiones de Health que salen del registro del proyecto."""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.intelligence.analysis import analyze
from app.intelligence.evidence import APP_SOURCES, ClaimType, EvidenceLedger
from app.intelligence.health.engine import DimensionResult, compute_health
from app.schemas.domain import (
    BudgetRow,
    HealthDimension,
    HealthStatus,
    Level,
    RegisterKind,
    RegisterRow,
    RegisterStatus,
    ResourceRow,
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
    assert "12\u00a0% del presupuesto" in result.reasons[0].text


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


class TestResources:
    def _status(self, *people: ResourceRow) -> tuple[HealthStatus, list[str]]:
        health = compute_health(project((), resources=people), EvidenceLedger())
        result = health.dimension(HealthDimension.RESOURCES)
        assert result is not None
        return result.status, [r.text for r in result.reasons]

    def test_part_time_people_are_not_unavailable(self) -> None:
        """Estar al 30 % es lo acordado, no una falta de capacidad."""
        status, reasons = self._status(
            ResourceRow(resource="Ana", allocation_pct=30),
            ResourceRow(resource="Beto", allocation_pct=20),
        )
        assert (status, reasons) == (HealthStatus.GREEN, [])

    def test_absences_reduce_availability_by_assigned_share(self) -> None:
        # Falta dos de las cuatro semanas quien aporta dos tercios del equipo.
        away = ((day(12, 28), day(1, 8, 2027)),)
        status, reasons = self._status(
            ResourceRow(resource="Ana", allocation_pct=100, absences=away),
            ResourceRow(resource="Beto", allocation_pct=50),
        )
        assert status is HealthStatus.RED
        assert reasons == ["Disponibilidad del equipo del 67\u00a0% en las próximas cuatro semanas"]

    def test_distant_absences_do_not_count_yet(self) -> None:
        away = ((day(3, 1, 2027), day(3, 31, 2027)),)
        status, _ = self._status(
            ResourceRow(resource="Ana", allocation_pct=100, key_resource=True, absences=away)
        )
        assert status is HealthStatus.GREEN

    def test_excel_total_without_dates_is_assumed_to_be_near(self) -> None:
        status, reasons = self._status(
            ResourceRow(resource="Ana", allocation_pct=100, absence_days=5, key_resource=True)
        )
        assert status is HealthStatus.ORANGE
        assert "Una persona clave estará ausente 5 días" in reasons


def test_a_plan_that_will_finish_late_is_not_green() -> None:
    """Nada ha vencido todavía, pero la proyección ya se pasa un mes."""
    late = analyze(
        project(
            (task("A", day(12, 21), day(2, 26, 2027)),),
            committed_end=day(1, 25, 2027),
        ),
        seed_name="x",
    )
    schedule = late.health.dimension(HealthDimension.SCHEDULE)
    assert schedule is not None
    assert schedule.status is HealthStatus.RED
    [reason] = schedule.reasons
    # Debió empezar el lunes y sigue sin empezar: tres días laborables más.
    assert "supera en 37 días la fecha comprometida" in reason.text
    assert reason.evidence.claim_type is ClaimType.INFERENCE
