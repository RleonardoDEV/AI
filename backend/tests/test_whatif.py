from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

from app.intelligence.analysis import ProjectAnalysis, analyze
from app.intelligence.whatif.engine import (
    AddCapacity,
    Change,
    DelayTask,
    DropTask,
    MoveDeadline,
    RemoveResource,
    ResolveBlock,
    ScaleEffort,
    ScenarioError,
    WhatIfResult,
    simulate,
)
from app.schemas.domain import HealthDimension, HealthStatus, ResourceRow, TaskStatus
from tests.factories import TODAY, day, done, project, task

Y = 2027


@pytest.fixture
def baseline() -> ProjectAnalysis:
    return analyze(
        project(
            (
                done("A", day(12, 7), day(12, 18), day(12, 18), owner="Ana"),
                task(
                    "B",
                    day(12, 14),
                    day(1, 8, Y),
                    status=TaskStatus.BLOCKED,
                    deps=["A"],
                    owner="Beto",
                    blocked_since=day(12, 21),
                    phase="Construcción",
                ),
                task("C", day(1, 11, Y), day(1, 22, Y), deps=["B"], owner="Ana", phase="Pruebas"),
                task("M", None, day(1, 22, Y), milestone=True, deps=["C"]),
            ),
            resources=(
                ResourceRow(resource="Ana", role="QA", allocation_pct=80),
                ResourceRow(resource="Beto", role="Dev", allocation_pct=80),
            ),
        ),
        seed_name="p",
    )


def _run(baseline: ProjectAnalysis, *changes: Change) -> WhatIfResult:
    return simulate(baseline, changes, seed_name="p")


def _shift(result: WhatIfResult) -> int:
    before = result.baseline.schedule.projected_finish
    after = result.scenario.schedule.projected_finish
    assert before is not None and after is not None
    return (after - before).days


class TestEffects:
    def test_no_effect_scenario_changes_nothing(self, baseline: ProjectAnalysis) -> None:
        """El azar es el mismo: sin cambio real, la diferencia es cero."""
        result = _run(baseline, ScaleEffort(pct=0))
        assert result.scenario.forecast == result.baseline.forecast

    def test_delay_moves_the_finish(self, baseline: ProjectAnalysis) -> None:
        assert _shift(_run(baseline, DelayTask(task="B", workdays=5))) == 7

    def test_unblocking_today_brings_it_forward(self, baseline: ProjectAnalysis) -> None:
        result = _run(baseline, ResolveBlock(task="B", on=TODAY))
        assert _shift(result) < 0
        dependencies = result.scenario.health.dimension(HealthDimension.DEPENDENCIES)
        assert dependencies is not None
        assert dependencies.status is HealthStatus.GREEN

    def test_losing_a_person_hurts_and_raises_the_load(self, baseline: ProjectAnalysis) -> None:
        gone = RemoveResource(resource="Ana", start=TODAY, end=day(2, 26, Y))
        result = _run(baseline, gone)
        assert _shift(result) > 0
        assert (result.baseline_load, result.scenario_load) == (80, 160)

    def test_pausing_only_affects_their_tasks(self, baseline: ProjectAnalysis) -> None:
        # En enero trabaja Beto (B); Ana no empieza con C hasta finales de mes.
        january = {"start": day(1, 4, Y), "end": day(1, 22, Y), "mode": "pause"}
        assert _shift(_run(baseline, RemoveResource(resource="Beto", **january))) == 21
        assert _shift(_run(baseline, RemoveResource(resource="Ana", **january))) == 0

    def test_adding_a_person_helps_but_not_from_day_one(self, baseline: ProjectAnalysis) -> None:
        result = _run(baseline, AddCapacity(start=TODAY, end=day(3, 31, Y)))
        assert _shift(result) < 0
        assert any("primeros" in note for note in result.assumptions)

    def test_cutting_scope(self, baseline: ProjectAnalysis) -> None:
        assert _shift(_run(baseline, DropTask(task="C"))) < 0

    def test_moving_the_deadline_changes_risk_not_dates(self, baseline: ProjectAnalysis) -> None:
        result = _run(baseline, MoveDeadline(end=day(3, 31, Y)))
        assert _shift(result) == 0
        assert result.scenario.forecast is not None and result.baseline.forecast is not None
        assert (
            result.scenario.forecast.delay_probability < result.baseline.forecast.delay_probability
        )

    def test_changes_add_up(self, baseline: ProjectAnalysis) -> None:
        result = _run(baseline, DelayTask(task="B", workdays=5), DelayTask(task="C", workdays=5))
        assert _shift(result) == 14
        assert len(result.changes) == 2


class TestHonesty:
    def test_it_always_says_it_is_a_simulation(self, baseline: ProjectAnalysis) -> None:
        notes = _run(baseline, DropTask(task="C")).assumptions
        assert any("no una predicción" in note for note in notes)

    def test_the_real_plan_is_untouched(self, baseline: ProjectAnalysis) -> None:
        _run(baseline, DropTask(task="C"))
        assert {t.task_id: t.status for t in baseline.data.tasks}["C"] is TaskStatus.NOT_STARTED


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (DropTask(task="NOPE"), "no existe"),
        (DelayTask(task="A", workdays=3), "ya está cerrada"),
        (ResolveBlock(task="C", on=TODAY), "no está bloqueada"),
        (RemoveResource(resource="Zoe", start=TODAY, end=TODAY), "no forma parte"),
        (ScaleEffort(phase="Nada", pct=10), "no tiene tareas abiertas"),
        (AddCapacity(role="Arquitecto", start=TODAY, end=TODAY), "Nadie en el equipo"),
    ],
)
def test_impossible_changes_are_explained(
    baseline: ProjectAnalysis, change: Change, message: str
) -> None:
    with pytest.raises(ScenarioError, match=message):
        _run(baseline, change)


def test_an_empty_scenario_is_rejected(baseline: ProjectAnalysis) -> None:
    with pytest.raises(ScenarioError, match="al menos un cambio"):
        _run(baseline)


def test_input_is_validated() -> None:
    adapter: TypeAdapter[Change] = TypeAdapter(Change)
    parsed = adapter.validate_python({"kind": "delay_task", "task": "B", "workdays": 3})
    assert isinstance(parsed, DelayTask)
    for bad in (
        {"kind": "delay_task", "task": "B", "workdays": 0},
        {"kind": "borrar_todo"},
        {"kind": "remove_resource", "resource": "A", "start": "2027-02-01", "end": "2027-01-01"},
    ):
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)
