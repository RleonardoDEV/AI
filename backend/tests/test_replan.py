"""Reajuste del plan: casos comprobados a mano y propiedades sobre planes al azar."""

from __future__ import annotations

import dataclasses
import datetime as dt
import random

import pytest

from app.intelligence.health.engine import ProjectData
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.network import build_network
from app.intelligence.schedule.planner import plan_schedule
from app.intelligence.schedule.replan import Move, MoveReason, Replan, ReplanOptions, replan
from app.intelligence.schedule.workload import OVERLOAD_PCT, compute_workload
from app.schemas.domain import Level, ResourceRow, TaskRow, TaskStatus
from tests.factories import TODAY, day, done, project, task

JAN = 2027


def plan(data: ProjectData, **options: object) -> Replan:
    network = build_network(data.tasks, data.as_of, resources=data.resources)
    if "keep" in options:
        options["keep"] = frozenset(options["keep"])  # type: ignore[call-overload]
    return replan(network, data.resources, ReplanOptions(**options))  # type: ignore[arg-type]


def moves(
    *tasks: TaskRow, team: tuple[ResourceRow, ...] = (), **options: object
) -> dict[str, Move]:
    return {m.key: m for m in plan(project(tasks, resources=team), **options).moves}


class TestDates:
    def test_overdue_work_starts_today_and_pushes_what_waits(self) -> None:
        got = moves(
            task("A", day(12, 14), day(12, 18)),
            task("B", day(12, 21), day(12, 23), deps=["A"]),
        )
        # 24, 25, 28, 29 y 30; después 31, 1 y 4.
        assert got["A"].after == (day(12, 24), day(12, 30))
        assert (got["A"].reason, got["A"].days) == (MoveReason.PAST, 8)
        assert "14\u00a0dic" in got["A"].detail
        assert got["B"].after == (day(12, 31), day(1, 4, JAN))
        assert got["B"].reason is MoveReason.DEPENDENCY
        assert "«Tarea A»" in got["B"].detail and "30\u00a0dic" in got["B"].detail

    def test_work_in_progress_keeps_its_start(self) -> None:
        got = moves(
            task("A", day(12, 7), day(12, 18), status=TaskStatus.IN_PROGRESS, progress_pct=50)
        )
        # Diez días, mitad hecha: quedan cinco.
        assert got["A"].after == (day(12, 7), day(12, 30))
        assert got["A"].reason is MoveReason.PROGRESS
        assert got["A"].detail == "Queda un 50\u00a0%: 5 días de trabajo."
        assert got["A"].effort_days == 10

    def test_what_is_on_time_does_not_move(self) -> None:
        result = plan(
            project(
                (
                    done("A", day(12, 1), day(12, 4), day(12, 8)),
                    task("B", day(12, 24), day(12, 30)),
                    task("C", day(12, 31), day(1, 8, JAN), deps=["A", "B"]),
                    task("M", None, day(1, 8, JAN), milestone=True, deps=["C"]),
                )
            )
        )
        assert result.moves == ()
        assert result.kept == 3

    def test_blocked_work_waits(self) -> None:
        got = moves(task("A", day(12, 21), day(12, 23), status=TaskStatus.BLOCKED))
        assert got["A"].after == (day(12, 31), day(1, 4, JAN))
        assert got["A"].reason is MoveReason.BLOCKED

    def test_milestone_follows_its_work_but_never_comes_forward(self) -> None:
        tasks = (
            task("A", day(12, 14), day(12, 18)),
            task("M", None, day(12, 18), milestone=True, deps=["A"]),
            task("END", None, day(2, 1, JAN), milestone=True, deps=["A"]),
        )
        got = moves(*tasks, pull_forward=True)
        assert got["M"].after == (day(12, 30), day(12, 30))
        assert "END" not in got

    def test_undated_work_gets_dates(self) -> None:
        got = moves(task("A", None, None, estimated_hours=16))
        assert got["A"].after == (day(12, 24), day(12, 25))
        assert (got["A"].reason, got["A"].days) == (MoveReason.UNDATED, None)
        assert got["A"].detail == "No tenía fechas."

    def test_undated_work_says_what_it_assumes_and_waits_for(self) -> None:
        got = moves(task("A", None, None), task("B", None, None, deps=["A"], estimated_hours=8))
        assert got["A"].detail == "No tenía fechas ni horas: se cuenta un día."
        assert got["B"].after == (day(12, 25), day(12, 25))
        assert got["B"].detail.startswith("No tenía fechas. ") and "«Tarea A»" in got["B"].detail

    def test_pulling_forward_is_optional(self) -> None:
        tasks = (
            task("A", day(1, 11, JAN), day(1, 13, JAN)),
            task("B", day(1, 18, JAN), day(1, 19, JAN), deps=["A"]),
        )
        assert moves(*tasks) == {}
        got = moves(*tasks, pull_forward=True)
        assert got["A"].after == (day(12, 24), day(12, 28))
        assert got["B"].after == (day(12, 29), day(12, 30))
        assert got["B"].reason is MoveReason.EARLIER
        assert "«Tarea A»" in got["B"].detail


class TestCapacity:
    ANA = ResourceRow(resource="Ana")

    def test_two_full_time_tasks_cannot_share_a_week(self) -> None:
        window = day(12, 28), day(1, 1, JAN)
        got = moves(
            task("A", *window, owner="Ana", estimated_hours=40),
            task("B", *window, owner="Ana", estimated_hours=40, priority=Level.HIGH),
            team=(self.ANA,),
        )
        # Manda la prioridad: la otra espera a la semana siguiente.
        assert list(got) == ["A"]
        assert got["A"].after == (day(1, 4, JAN), day(1, 8, JAN))
        assert got["A"].reason is MoveReason.CAPACITY
        assert got["A"].detail == "Ana tiene ocupada la semana del 28\u00a0dic con «Tarea B»."

    def test_part_time_work_can_overlap(self) -> None:
        window = day(12, 28), day(1, 1, JAN)
        assert (
            moves(
                task("A", *window, owner="Ana", estimated_hours=20),
                task("B", *window, owner="Ana", estimated_hours=20),
                team=(self.ANA,),
            )
            == {}
        )

    def test_dedication_limits_the_week(self) -> None:
        half = ResourceRow(resource="Ana", allocation_pct=50)
        window = day(12, 28), day(1, 1, JAN)
        got = moves(
            task("A", *window, owner="Ana", estimated_hours=20),
            task("B", *window, owner="Ana", estimated_hours=20),
            team=(half,),
        )
        assert got["B"].after == (day(1, 4, JAN), day(1, 8, JAN))

    def test_other_people_do_not_interfere(self) -> None:
        window = day(12, 28), day(1, 1, JAN)
        assert (
            moves(
                task("A", *window, owner="Ana", estimated_hours=40),
                task("B", *window, owner="Luis", estimated_hours=40),
                task("C", *window, estimated_hours=40),
                team=(self.ANA,),
            )
            == {}
        )

    def test_absence_delays_the_start(self) -> None:
        away = ResourceRow(resource="Ana", absences=((day(12, 28), day(12, 30)),))
        got = moves(
            task("A", day(12, 28), day(1, 1, JAN), owner="Ana", estimated_hours=40), team=(away,)
        )
        assert got["A"].after == (day(12, 31), day(1, 6, JAN))
        assert got["A"].reason is MoveReason.ABSENCE
        assert "Ana no está" in got["A"].detail

    def test_absence_in_the_middle_stretches_the_task_only_once(self) -> None:
        away = ResourceRow(resource="Ana", absences=((day(12, 28), day(12, 29)),))
        data = project((task("A", day(12, 24), day(12, 30), owner="Ana"),), resources=(away,))
        result = plan(data)
        [move] = result.moves
        assert move.after == (day(12, 24), day(1, 1, JAN))
        assert move.reason is MoveReason.ABSENCE
        assert move.effort_days == 5
        again = dataclasses.replace(data, tasks=result.applied_to(data.tasks))
        assert plan(again).moves == ()
        projected = plan_schedule(again.tasks, TODAY, resources=again.resources).task("A")
        assert projected is not None and projected.slip_days == 0

    def test_a_task_that_never_fits_says_so(self) -> None:
        result = plan(
            project(
                (task("A", day(12, 28), day(1, 1, JAN), owner="Ana", estimated_hours=100),),
                resources=(self.ANA,),
            )
        )
        assert result.moves == ()
        [warning] = result.warnings
        assert "pide 20\u00a0h al día" in warning and "puede dar 8\u00a0h" in warning

    def test_parallel_work_already_started_is_reported(self) -> None:
        extra = {"status": TaskStatus.IN_PROGRESS, "progress_pct": 50, "owner": "Ana"}
        result = plan(
            project(
                (
                    task("A", day(12, 21), day(1, 1, JAN), estimated_hours=80, **extra),
                    task("B", day(12, 21), day(1, 1, JAN), estimated_hours=80, **extra),
                ),
                resources=(self.ANA,),
            )
        )
        assert any("«Tarea A» y «Tarea B» coinciden" in w for w in result.warnings)

    def test_leaving_the_project_is_a_warning(self) -> None:
        leaves = ResourceRow(resource="Ana", available_to=day(12, 31))
        result = plan(
            project((task("A", day(12, 28), day(1, 8, JAN), owner="Ana"),), resources=(leaves,))
        )
        assert any("deja el proyecto el 31\u00a0dic" in w for w in result.warnings)


class TestPinned:
    def test_pinned_work_stays_and_the_rest_adapts(self) -> None:
        window = day(12, 28), day(1, 1, JAN)
        tasks = (
            task("A", *window, owner="Ana", estimated_hours=40),
            task("B", *window, owner="Ana", estimated_hours=40, priority=Level.HIGH),
        )
        got = moves(*tasks, team=(TestCapacity.ANA,), keep=["A"])
        assert list(got) == ["B"]

    def test_impossible_pins_are_reported(self) -> None:
        tasks = (
            task("A", day(12, 14), day(12, 18)),
            task("B", day(12, 28), day(12, 28), deps=["A"]),
            task("C", day(12, 10), day(12, 11)),
        )
        result = plan(project(tasks), keep=["B", "C"])
        assert [m.key for m in result.moves] == ["A"]
        assert any("«Tarea B» está fijada y empieza antes" in w for w in result.warnings)
        assert any(
            "«Tarea C» está fijada en una fecha que ya ha pasado" in w for w in result.warnings
        )


def _random_project(seed: int) -> ProjectData:
    """Un plan desordenado: solapes, retrasos, bloqueos, ausencias y dedicaciones parciales."""
    rng = random.Random(seed)
    calendar = WorkCalendar()
    people = [f"P{i}" for i in range(rng.randint(1, 4))]
    team = []
    for name in people:
        first = TODAY + dt.timedelta(days=rng.randint(-10, 40))
        away = (
            ((first, first + dt.timedelta(days=rng.randint(0, 12))),) if rng.random() < 0.6 else ()
        )
        team.append(
            ResourceRow(
                resource=name, allocation_pct=rng.choice([50, 80, 100, 100, 130]), absences=away
            )
        )
    tasks: list[TaskRow] = []
    for number in range(rng.randint(4, 22)):
        start = calendar.on_or_after(TODAY + dt.timedelta(days=rng.randint(-30, 60)))
        length = rng.randint(1, 15)
        end = calendar.shift(start, length - 1)
        status = rng.choice(
            [TaskStatus.NOT_STARTED] * 4
            + [TaskStatus.IN_PROGRESS] * 2
            + [TaskStatus.BLOCKED, TaskStatus.DONE]
        )
        if start > TODAY and status is not TaskStatus.BLOCKED:
            status = TaskStatus.NOT_STARTED
        extra: dict[str, object] = {"status": status, "owner": rng.choice([*people, None])}
        if status in (TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED):
            extra["progress_pct"] = rng.choice([None, 0, 20, 55, 90])
        if status is TaskStatus.DONE:
            extra |= {"actual_start": start, "actual_end": min(end, TODAY)}
        if rng.random() < 0.7:
            extra["estimated_hours"] = float(length * rng.randint(2, 8))
        if rng.random() < 0.3:
            extra["priority"] = rng.choice(list(Level))
        deps = rng.sample([t.task_id for t in tasks], k=min(len(tasks), rng.choice([0, 0, 1, 2])))
        tasks.append(task(f"T{number}", start, end, deps=deps, **extra))
    last = max(t.planned_end for t in tasks if t.planned_end)
    tasks.append(task("END", None, last, milestone=True, deps=[t.task_id for t in tasks[-3:]]))
    return project(tuple(tasks), resources=tuple(team))


@pytest.mark.parametrize("pull_forward", [False, True])
@pytest.mark.parametrize("seed", range(60))
def test_every_replanned_schedule_can_be_met(seed: int, pull_forward: bool) -> None:
    data = _random_project(seed)
    result = plan(data, pull_forward=pull_forward)
    after = dataclasses.replace(data, tasks=result.applied_to(data.tasks))
    before = {t.task_id: t for t in data.tasks}

    for row in after.tasks:
        old = before[row.task_id]
        # Solo cambian fechas, y nunca lo que ya está hecho.
        same = {"planned_start", "planned_end", "effort_days"}
        assert row.model_dump(exclude=same) == old.model_dump(exclude=same)
        if not row.is_open:
            assert row == old
            continue
        assert row.planned_end is not None and row.planned_end >= TODAY
        if not pull_forward and old.planned_end is not None:
            assert row.planned_end >= old.planned_end
        if row.status is TaskStatus.IN_PROGRESS or (row.progress_pct or 0) > 0:
            continue
        for key in row.depends_on:
            dep = next(t for t in after.tasks if t.task_id == key)
            limit = dep.actual_end if dep.status is TaskStatus.DONE else dep.planned_end
            assert limit is not None
            if row.milestone:
                assert row.planned_end >= limit
            else:
                assert row.planned_start is not None and row.planned_start > limit

    # La proyección del propio motor confirma cada fecha.
    network = build_network(after.tasks, TODAY, resources=after.resources)
    schedule = plan_schedule(after.tasks, TODAY, network=network)
    assert all(t.slip_days <= 0 for t in schedule.tasks if t.status is not TaskStatus.DONE)

    # Volver a reajustarlo no mueve nada.
    assert plan(after).moves == ()

    # Las semanas que siguen sobrecargadas están avisadas.
    load = compute_workload(after, network, schedule, calendar=WorkCalendar(), weeks=40)
    for person in load:
        if person.overloaded_weeks:
            assert any(person.name in w for w in result.warnings), (person.name, OVERLOAD_PCT)
