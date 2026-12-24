from __future__ import annotations

import pytest

from app.intelligence.warning.engine import Severity, WarningSignal, detect_warnings

WEEKS = ("2026-W49", "2026-W50", "2026-W51", "2026-W52")


def _signals(metric: str, *values: float | None, **other: tuple[float, ...]) -> dict:
    weeks = [f"2026-W{52 - len(values) + 1 + i}" for i in range(len(values))]
    points = [
        (week, {metric: value, **{k: v[i] for k, v in other.items()}})
        for i, (week, value) in enumerate(zip(weeks, values, strict=True))
    ]
    return {s.rule.id: s for s in detect_warnings(points)}


def _delay(*values: float | None) -> WarningSignal | None:
    return _signals("delay_probability", *values).get("delay_risk")


class TestTrigger:
    def test_the_example_in_the_docs(self) -> None:
        """20 → 27 → 41 → 63 de docs/05 §2."""
        signal = _delay(20, 27, 41, 63)
        assert signal is not None
        assert signal.change == 43
        assert signal.severity is Severity.WARNING
        assert [v for _, v in signal.series] == [20, 27, 41, 63]

    def test_high_but_stable_is_not_an_alert(self) -> None:
        assert _delay(80, 80, 80, 80) is None

    def test_improving_is_not_an_alert(self) -> None:
        assert _delay(80, 70, 55, 40) is None

    def test_growing_but_still_irrelevant(self) -> None:
        assert _delay(2, 8, 15, 22) is None

    def test_too_small_a_change(self) -> None:
        assert _delay(50, 53, 56, 59) is None

    def test_a_dip_breaks_the_trend(self) -> None:
        assert _delay(20, 50, 40, 70) is None

    def test_one_flat_week_does_not(self) -> None:
        assert _delay(20, 40, 40, 70) is not None

    def test_needs_enough_history(self) -> None:
        assert _delay(20, 40, 70) is None

    def test_missing_week_is_not_interpolated(self) -> None:
        assert _delay(20, None, 41, 63) is None

    def test_only_the_last_four_weeks_count(self) -> None:
        assert _delay(90, 95, 20, 27, 41, 63) is not None


@pytest.mark.parametrize(
    ("last", "severity"),
    [(35, Severity.INFO), (55, Severity.WARNING), (85, Severity.CRITICAL)],
)
def test_severity_bands(last: float, severity: Severity) -> None:
    signal = _delay(5, 12, 20, last)
    assert signal is not None
    assert signal.severity is severity


def test_metrics_where_less_is_worse() -> None:
    signals = _signals("ev", 98, 94, 88, 78, pv=(100, 100, 100, 100))
    assert signals["schedule_performance"].severity is Severity.CRITICAL
    assert signals["schedule_performance"].slope < 0


def test_contributors_show_what_moved() -> None:
    signal = _signals(
        "delay_probability", 20, 27, 41, 63, tasks_blocked=(1, 2, 3, 4), risk_exposure=(9, 9, 9, 9)
    )["delay_risk"]
    assert [(c.metric, c.before, c.now) for c in signal.contributors] == [("tasks_blocked", 1, 4)]


def test_most_severe_first() -> None:
    signals = detect_warnings(
        [
            (week, {"tasks_blocked": blocked, "delay_probability": risk})
            for week, blocked, risk in zip(WEEKS, (0, 1, 2, 3), (20, 40, 60, 90), strict=True)
        ]
    )
    assert [s.rule.id for s in signals] == ["delay_risk", "blocked_tasks"]
