from __future__ import annotations

import datetime as dt

import pytest

from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.network import build_network
from app.intelligence.schedule.planner import plan_schedule
from app.schemas.domain import ResourceRow, TaskStatus
from tests.factories import TODAY, day, done, task

JAN = 2027


class TestCalendar:
    def test_counts_only_workdays(self) -> None:
        # Jueves 24 a miércoles 30: jueves, viernes, lunes, martes, miércoles.
        assert WorkCalendar().count(day(12, 24), day(12, 30)) == 5

    def test_holidays_are_not_workdays(self) -> None:
        calendar = WorkCalendar(frozenset({day(12, 25)}))
        assert calendar.count(day(12, 24), day(12, 30)) == 4
        assert calendar.shift(day(12, 24), 1) == day(12, 28)

    def test_weekend_rolls_forward(self) -> None:
        assert WorkCalendar().on_or_after(day(12, 26)) == day(12, 28)

    def test_dates_survive_a_round_trip(self) -> None:
        grid = WorkCalendar().grid(day(12, 1))
        assert grid.start_date(grid.start_time(day(12, 17))) == day(12, 17)
        assert grid.finish_date(grid.finish_time(day(12, 18))) == day(12, 18)

    @pytest.mark.parametrize("origin", [day(12, 24), day(12, 26), day(12, 27), day(12, 28)])
    @pytest.mark.parametrize("today", [day(12, 26), day(12, 27), day(12, 28)])
    def test_a_weekend_starts_on_monday(self, origin: dt.date, today: dt.date) -> None:
        """También si el plan entero empieza después: no puede caer en el viernes pasado."""
        grid = WorkCalendar().grid(origin)
        assert grid.start_date(grid.start_time(today)) == day(12, 28)
        assert grid.finish_time(day(12, 25)) == grid.start_time(day(12, 28))


class TestProjection:
    """Fechas comprobadas a mano sobre el calendario."""

    def test_delay_propagates_through_dependencies(self) -> None:
        result = plan_schedule(
            (
                # 10 días laborables, mitad hecha: quedan 5 → 24, 25, 28, 29 y 30.
                task("B", day(12, 7), day(12, 18), status=TaskStatus.IN_PROGRESS, progress_pct=50),
                # 9 días laborables a partir del 31 → 12 de enero.
                task("C", day(12, 21), day(12, 31), deps=["B"]),
            ),
            TODAY,
        )
        first, second = result.task("B"), result.task("C")
        assert first is not None and second is not None
        assert first.finish == day(12, 30)
        assert (second.start, second.finish) == (day(12, 31), day(1, 12, JAN))
        assert second.slip_days == 8
        assert result.slip_calendar_days == 12

    def test_float_and_critical_path(self) -> None:
        result = plan_schedule(
            (
                task("A", day(12, 24), day(12, 28)),
                task("LONG", day(12, 29), day(1, 6, JAN), deps=["A"]),
                task("SHORT", day(12, 29), day(12, 30), deps=["A"]),
                task("END", None, day(1, 7, JAN), milestone=True, deps=["LONG", "SHORT"]),
            ),
            TODAY,
        )
        assert result.critical_path == ("END",)
        # El hito está planificado un día después del fin de LONG.
        long, short = result.task("LONG"), result.task("SHORT")
        assert long is not None and short is not None
        assert long.float_days == 1
        assert short.float_days == 6

    def test_overdue_milestone_cannot_happen_in_the_past(self) -> None:
        result = plan_schedule((task("M", None, day(12, 10), milestone=True),), TODAY)
        milestone = result.task("M")
        assert milestone is not None
        assert milestone.finish == TODAY
        assert milestone.slip_days == 10

    def test_absence_pushes_the_finish(self) -> None:
        tasks = (task("A", day(12, 24), day(12, 30), owner="Ana"),)
        away = ResourceRow(resource="Ana", absences=((day(12, 25), day(12, 28)),))
        assert plan_schedule(tasks, TODAY).projected_finish == day(12, 30)
        # Falta el viernes y el lunes: dos días laborables más.
        assert plan_schedule(tasks, TODAY, resources=(away,)).projected_finish == day(1, 1, JAN)

    def test_overallocation_slows_the_work(self) -> None:
        tasks = (task("A", day(12, 24), day(12, 30), owner="Ana"),)
        overloaded = ResourceRow(resource="Ana", allocation_pct=125)
        # 5 días de trabajo al 80 % de ritmo son 6,25: termina el séptimo día.
        result = plan_schedule(tasks, TODAY, resources=(overloaded,))
        assert result.projected_finish == day(1, 1, JAN)

    def test_being_blocked_never_brings_a_task_forward(self) -> None:
        planned = task("A", day(1, 18, JAN), day(1, 22, JAN))
        blocked = planned.model_copy(update={"status": TaskStatus.BLOCKED})
        assert plan_schedule((planned,), TODAY).projected_finish == day(1, 22, JAN)
        assert plan_schedule((blocked,), TODAY).projected_finish == day(1, 22, JAN)

    def test_closed_tasks_keep_their_real_dates(self) -> None:
        result = plan_schedule((done("A", day(12, 1), day(12, 4), day(12, 8)),), TODAY)
        assert result.projected_finish == day(12, 8)
        assert result.critical_path == ()

    def test_cancelled_tasks_do_not_hold_back_the_plan(self) -> None:
        result = plan_schedule(
            (
                task("A", day(12, 1), day(3, 1, JAN), status=TaskStatus.CANCELLED),
                task("B", day(12, 24), day(12, 24), deps=["A"]),
            ),
            TODAY,
        )
        assert result.projected_finish == TODAY
        assert result.issues == ()


class TestUndatedWork:
    """Sin fechas ni nada de lo que deducirlas no se inventa cuándo se hará."""

    def test_a_plan_without_dates_has_no_end(self) -> None:
        tasks = (task("A", None, None, estimated_hours=40), task("B", None, None, deps=["A"]))
        result = plan_schedule(tasks, TODAY)
        assert result.projected_finish is None
        assert result.critical_path == ()
        assert all(t.supposed and t.slip_days == 0 for t in result.tasks)
        assert "2 tareas sin fechas: se supone que pueden empezar ya" in " ".join(
            result.assumptions
        )

    def test_dates_can_come_from_what_goes_before(self) -> None:
        result = plan_schedule(
            (
                task("A", day(12, 28), day(12, 31)),
                # Se sabe cuánto dura y detrás de qué va: del 1 al 5 de enero.
                task("B", None, None, deps=["A"], estimated_hours=24),
                task("M", None, None, deps=["B"], milestone=True),
                # De esta, cuánto dura no lo sabe nadie.
                task("C", None, None, deps=["A"]),
                task("D", None, None, deps=["C"], estimated_hours=8),
            ),
            TODAY,
        )
        assert {t.key for t in result.tasks if t.supposed} == {"C", "D"}
        following = result.task("B")
        assert following is not None
        assert (following.start, following.finish) == (day(1, 1, JAN), day(1, 5, JAN))
        assert result.projected_finish == day(1, 5, JAN)
        assert any("2 tareas sin fechas" in note for note in result.assumptions)

    def test_what_is_finished_has_its_real_date(self) -> None:
        result = plan_schedule(
            (
                done("A", day(12, 7), day(12, 11), day(12, 10)),
                task("B", None, None, status=TaskStatus.DONE, actual_end=day(12, 18)),
                task("C", None, None, status=TaskStatus.DONE),
                task("D", None, None, deps=["B"], estimated_hours=16),
            ),
            TODAY,
        )
        assert {t.key for t in result.tasks if t.supposed} == {"C"}
        # Lo que queda va detrás de algo terminado: puede empezar hoy.
        assert result.projected_finish == day(12, 25)


class TestPlanDefects:
    """Un plan con defectos se calcula igual y dice qué está mal."""

    def test_cycle_is_reported_and_does_not_hang(self) -> None:
        result = plan_schedule(
            (
                task("A", day(12, 24), day(12, 28), deps=["C"]),
                task("B", day(12, 29), day(12, 30), deps=["A"]),
                task("C", day(12, 31), day(1, 4, JAN), deps=["B"]),
            ),
            TODAY,
        )
        assert len(result.tasks) == 3
        assert [i.kind for i in result.issues] == ["dependency_cycle"]

    @pytest.mark.parametrize(
        ("tasks", "kind"),
        [
            ((task("A", day(12, 24), day(12, 28), deps=["GHOST"]),), "missing_dependency"),
            ((task("A", day(12, 24), day(12, 28), deps=["A"]),), "dependency_cycle"),
            ((task("A", day(12, 28), day(12, 24)),), "inverted_dates"),
            ((task("A", None, None),), "no_dates"),
            (
                (task("A", day(12, 1), day(12, 4), status=TaskStatus.DONE),),
                "done_without_end",
            ),
        ],
    )
    def test_defects_are_named(self, tasks: tuple, kind: str) -> None:
        assert kind in [i.kind for i in plan_schedule(tasks, TODAY).issues]

    def test_owner_leaving_early_is_flagged(self) -> None:
        leaving = ResourceRow(resource="Ana", available_to=day(12, 28))
        tasks = (task("A", day(12, 24), day(12, 30), owner="Ana"),)
        network = build_network(tasks, TODAY, resources=(leaving,))
        assert [i.kind for i in network.issues] == ["owner_unavailable"]

    def test_empty_plan(self) -> None:
        result = plan_schedule((), TODAY)
        assert result.projected_finish is None


class TestProgressSource:
    """Un avance estimado nunca se presenta como declarado."""

    @pytest.mark.parametrize(
        ("extra", "expected", "source"),
        [
            ({"progress_pct": 40}, 40.0, "declared"),
            ({"estimated_hours": 100, "actual_hours": 25}, 25.0, "hours"),
            # Por encima de lo estimado no significa terminada.
            ({"estimated_hours": 10, "actual_hours": 80}, 90.0, "hours"),
        ],
    )
    def test_source(self, extra: dict, expected: float, source: str) -> None:
        started = task("A", day(12, 7), day(1, 8, JAN), status=TaskStatus.IN_PROGRESS, **extra)
        item = plan_schedule((started,), TODAY).task("A")
        assert item is not None
        assert (item.progress_pct, item.progress_source) == (expected, source)


def test_grid_ignores_time_of_day() -> None:
    assert WorkCalendar().is_workday(dt.date(2026, 12, 24))
    assert not WorkCalendar().is_workday(dt.date(2026, 12, 26))
