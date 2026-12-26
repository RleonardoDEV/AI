from __future__ import annotations

import pytest

from app.intelligence.prediction.delay import DelayForecast, forecast_delay, load_model
from app.intelligence.schedule.network import build_network
from app.schemas.domain import Level, ResourceRow, RiskRow, RiskStatus, TaskRow, TaskStatus
from tests.factories import TODAY, day, done, task

Y = 2027


def _plan(**overrides: TaskRow) -> tuple[TaskRow, ...]:
    base = {
        "A": done("A", day(12, 1), day(12, 11), day(12, 11)),
        "B": task("B", day(12, 14), day(1, 8, Y), status=TaskStatus.IN_PROGRESS, progress_pct=45),
        "C": task("C", day(1, 11, Y), day(1, 29, Y), deps=["B"]),
        "M": task("M", None, day(1, 29, Y), milestone=True, deps=["C"]),
    }
    return tuple({**base, **overrides}.values())


def _forecast(
    tasks: tuple[TaskRow, ...],
    risks: tuple[RiskRow, ...] = (),
    resources: tuple[ResourceRow, ...] = (),
    seed: str = "p",
) -> DelayForecast:
    network = build_network(tasks, TODAY, resources=resources)
    result = forecast_delay(network, risks, committed_end=day(1, 29, Y), seed_name=seed)
    assert result is not None
    return result


HIGH_RISK = RiskRow(
    risk_id="R", description="r", status=RiskStatus.OPEN, probability=Level.HIGH, impact=Level.HIGH
)


def test_without_dates_there_is_nothing_to_simulate() -> None:
    network = build_network((task("A", None, None), task("B", None, None, deps=["A"])), TODAY)
    assert forecast_delay(network, committed_end=day(1, 29, Y), seed_name="p") is None


class TestExplanation:
    def test_factors_add_up_to_the_probability(self) -> None:
        """docs/05 §4: misma unidad que la salida y suma exacta."""
        blocked = task(
            "C",
            day(1, 11, Y),
            day(1, 29, Y),
            deps=["B"],
            status=TaskStatus.BLOCKED,
            blocked_since=day(12, 10),
        )
        result = _forecast(_plan(C=blocked), (HIGH_RISK,))
        total = result.base_probability + sum(f.points for f in result.factors)
        assert total == pytest.approx(result.delay_probability, abs=0.3)

    def test_each_problem_shows_up_in_its_own_factor(self) -> None:
        def points(result: DelayForecast) -> dict[str, float]:
            return {f.key: f.points for f in result.factors}

        assert points(_forecast(_plan()))["risks"] == 0
        assert points(_forecast(_plan(), (HIGH_RISK,)))["risks"] > 20

        away = ResourceRow(resource="Ana", absences=((day(1, 4, Y), day(1, 29, Y)),))
        owned = _plan(C=task("C", day(1, 11, Y), day(1, 29, Y), deps=["B"], owner="Ana"))
        assert points(_forecast(owned, resources=(away,)))["capacity"] > 20

    def test_healthy_plan_has_low_risk(self) -> None:
        early = task("B", day(12, 14), day(1, 8, Y), status=TaskStatus.IN_PROGRESS, progress_pct=95)
        assert _forecast(_plan(B=early)).delay_probability < 25

    def test_mitigating_a_risk_lowers_the_probability(self) -> None:
        mitigated = HIGH_RISK.model_copy(update={"status": RiskStatus.MITIGATING})
        open_risk = _forecast(_plan(), (HIGH_RISK,)).delay_probability
        assert _forecast(_plan(), (mitigated,)).delay_probability < open_risk

    def test_closed_risks_do_not_count(self) -> None:
        closed = HIGH_RISK.model_copy(update={"status": RiskStatus.CLOSED})
        assert _forecast(_plan(), (closed,)) == _forecast(_plan())


class TestReproducibility:
    def test_same_data_same_result(self) -> None:
        assert _forecast(_plan(), (HIGH_RISK,)) == _forecast(_plan(), (HIGH_RISK,))

    def test_unrelated_task_does_not_reshuffle_the_samples(self) -> None:
        """Comparar escenarios exige que el azar no cambie entre ellos."""
        extra = task("Z", day(12, 24), day(12, 28))
        with_extra = _forecast((*_plan(), extra))
        assert with_extra.delay_probability == _forecast(_plan()).delay_probability

    def test_features_hash_changes_with_the_data(self) -> None:
        moved = task("C", day(1, 11, Y), day(1, 28, Y), deps=["B"])
        assert _forecast(_plan()).features_hash != _forecast(_plan(C=moved)).features_hash

    def test_records_model_version(self) -> None:
        result = _forecast(_plan())
        assert (result.model_id, result.model_version) == (
            load_model()["id"],
            load_model()["version"],
        )


class TestShape:
    def test_percentiles_are_ordered(self) -> None:
        result = _forecast(_plan(), (HIGH_RISK,))
        assert result.p10 <= result.p50 <= result.p80 <= result.p90

    def test_histogram_is_a_distribution(self) -> None:
        bins = _forecast(_plan(), (HIGH_RISK,)).histogram
        assert sum(b.probability for b in bins) == pytest.approx(100, abs=0.5)
        assert bins[-1].cumulative == 100
        assert [b.date for b in bins] == sorted(b.date for b in bins)

    def test_criticality_measures_how_often_a_task_sets_the_date(self) -> None:
        result = _forecast(_plan())
        assert result.next_milestone is not None
        assert result.next_milestone.key == "M"
        # C acaba justo en la fecha del hito: la marca solo cuando se retrasa.
        assert 0.4 < result.criticality["C"] < 0.7
        late = task("C", day(1, 11, Y), day(1, 29, Y), deps=["B"], status=TaskStatus.BLOCKED)
        assert _forecast(_plan(C=late)).criticality["C"] > result.criticality["C"]

    def test_slower_history_worsens_the_forecast(self) -> None:
        on_time = tuple(done(f"H{i}", day(11, 2), day(11, 6), day(11, 6)) for i in range(8))
        double = tuple(done(f"H{i}", day(11, 2), day(11, 6), day(11, 13)) for i in range(8))
        assert (
            _forecast((*_plan(), *double)).delay_probability
            > _forecast((*_plan(), *on_time)).delay_probability + 20
        )


class TestNoData:
    """Sin plan no se inventa un pronóstico."""

    def test_no_committed_date(self) -> None:
        network = build_network(_plan(), TODAY)
        assert forecast_delay(network, committed_end=None, seed_name="p") is None

    def test_everything_closed(self) -> None:
        network = build_network((done("A", day(12, 1), day(12, 4), day(12, 4)),), TODAY)
        assert forecast_delay(network, committed_end=day(12, 4), seed_name="p") is None
