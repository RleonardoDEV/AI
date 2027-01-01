from __future__ import annotations

from itertools import pairwise

import pytest

from app.intelligence.analysis import analyze
from app.intelligence.kpi.catalog import build_kpi, builtin_kpis, kpi_value
from app.intelligence.kpi.evm import EvmResult, planned_curve
from app.intelligence.kpi.formula import FormulaError, evaluate, parse_formula
from app.intelligence.kpi.history import comparable_weeks
from app.intelligence.kpi.metrics import aggregate_metrics, metric_catalog
from app.schemas.domain import (
    BudgetRow,
    ClaimType,
    HealthDimension,
    HealthStatus,
    RegisterKind,
    RegisterRow,
    RegisterStatus,
    ResourceRow,
    TaskRow,
    TaskStatus,
)
from tests.factories import TODAY, day, done, project, task


class TestFormula:
    def _value(self, source: str, **values: float | None) -> float | None:
        return evaluate(parse_formula(source, metric_catalog()), values)

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("ev / pv", 0.75),
            ("100 * (ev - pv) / pv", -25.0),
            ("-ev + pv", 1.0),
            ("max(ev, pv, 10)", 10.0),
            ("round(ev / pv, 1)", 0.8),
            ("si(ev < pv, 1, 0)", 1.0),
            ("coalesce(ac, ev)", 3.0),
        ],
    )
    def test_arithmetic(self, source: str, expected: float) -> None:
        assert self._value(source, ev=3, pv=4, ac=None) == pytest.approx(expected)

    def test_unknown_operand_makes_the_result_unknown(self) -> None:
        """Sin dato no vale cero."""
        assert self._value("ev + ac", ev=3, ac=None) is None
        assert self._value("max(ev, ac)", ev=3, ac=None) is None
        assert self._value("si(ac > 0, 1, 0)", ac=None) is None

    def test_division_by_zero_is_unknown_not_an_error(self) -> None:
        assert self._value("ev / pv", ev=3, pv=0) is None

    @pytest.mark.parametrize(
        "source",
        [
            "__import__('os').system('id')",
            "ev.__class__",
            "[x for x in (1, 2)]",
            "lambda: 1",
            "ev ** 999999",
            "'texto'",
            "True",
            "ev if pv else ac",
            "open('x')",
            "(ev := 3)",
            "min(ev, key=abs)",
            "ev[0]",
            "1 +",
            "",
        ],
    )
    def test_anything_outside_the_closed_list_is_rejected(self, source: str) -> None:
        with pytest.raises(FormulaError):
            parse_formula(source, metric_catalog())

    def test_size_limits(self) -> None:
        with pytest.raises(FormulaError, match="supera"):
            parse_formula("1+" * 300 + "1", metric_catalog())
        with pytest.raises(FormulaError):
            parse_formula("-" * 390 + "1", metric_catalog())

    def test_typo_gets_a_suggestion(self) -> None:
        with pytest.raises(FormulaError, match="¿Querías decir «tasks_blocked»?"):
            parse_formula("task_blocked", metric_catalog())


class TestEarnedValue:
    """Ejemplo calculado a mano: dos tareas de 40 h y presupuesto de 8.000 €."""

    def _analysis(self, spent: float = 5000):  # noqa: ANN202
        return analyze(
            project(
                (
                    done("A", day(12, 14), day(12, 18), day(12, 18), estimated_hours=40),
                    # 5 días, del 21 al 28 sin contar el fin de semana. A día 24
                    # tocaban 4 de 6 días: 21, 22, 23, 24, 25 y 28.
                    task(
                        "B",
                        day(12, 21),
                        day(12, 28),
                        status=TaskStatus.IN_PROGRESS,
                        progress_pct=50,
                        estimated_hours=40,
                    ),
                ),
                budget=(
                    BudgetRow(item="Dev", planned_amount=8000, actual_amount=spent, currency="EUR"),
                ),
            ),
            seed_name="p",
        )

    def test_indices(self) -> None:
        evm = self._analysis().evm
        assert evm is not None
        assert (evm.bac, evm.ac, evm.currency) == (8000, 5000, "EUR")
        assert evm.ev == pytest.approx(6000)  # 4000 + 50 % de 4000
        assert evm.pv == pytest.approx(4000 + 4000 * 4 / 6)
        assert evm.spi == pytest.approx(6000 / 6666.67, rel=1e-3)
        assert evm.cpi == pytest.approx(1.2)
        assert evm.eac == pytest.approx(8000 / 1.2)

    def test_planned_curve_goes_from_zero_to_budget(self) -> None:
        evm = self._analysis().evm
        assert evm is not None
        values = [p.planned_value for p in planned_curve(self._analysis().network, evm)]
        assert values[0] == 0
        assert values[-1] == 8000
        assert values == sorted(values)

    def test_without_budget_it_is_measured_in_hours(self) -> None:
        analysis = analyze(
            project((task("A", day(12, 21), day(12, 28), estimated_hours=40),)), seed_name="p"
        )
        assert analysis.evm is not None
        assert analysis.evm.unit == "hours"
        # Horas no son euros: las métricas monetarias quedan sin dato.
        assert analysis.metrics["bac"] is None
        assert analysis.metrics["planned_work"] == 40

    def test_a_task_without_hours_counts_for_as_long_as_it_lasts(self) -> None:
        """Una jornada por día. Con cero, no contaría y el avance sería el de las demás."""
        analysis = analyze(
            project(
                (
                    done("A", day(12, 14), day(12, 18), day(12, 18)),
                    task("B", day(12, 28), day(1, 8, 2027), estimated_hours=40),
                    task("M", None, day(1, 8, 2027), milestone=True),
                )
            ),
            seed_name="p",
        )
        assert (analysis.metrics["earned_work"], analysis.metrics["planned_work"]) == (40, 80)

    def test_without_money_or_hours_there_is_progress_but_no_cost(self) -> None:
        analysis = analyze(
            project(
                (
                    done("A", day(12, 14), day(12, 18), day(12, 18)),
                    # Va por el 10 % y a día de hoy tocaba el 40 %: cuatro días de diez.
                    task(
                        "B",
                        day(12, 21),
                        day(1, 1, 2027),
                        status=TaskStatus.IN_PROGRESS,
                        progress_pct=10,
                    ),
                )
            ),
            seed_name="p",
        )
        assert analysis.evm is not None and not analysis.evm.has_estimates
        assert analysis.evm.spi == pytest.approx((40 + 8) / (40 + 32))
        # El KPI no necesita presupuesto para decir lo mismo.
        spi = kpi_value(builtin_kpis()["spi"], analysis.metrics)
        assert spi.value == pytest.approx(analysis.evm.spi)

    def test_undated_work_is_neither_late_nor_early(self) -> None:
        def evm(*tasks: TaskRow) -> tuple[EvmResult, list[float]]:
            analysis = analyze(project(tasks), seed_name="p")
            assert analysis.evm is not None
            values = [p.planned_value for p in planned_curve(analysis.network, analysis.evm)]
            assert values == sorted(values)
            return analysis.evm, values

        past = done("A", day(12, 14), day(12, 18), day(12, 18), estimated_hours=40)
        ahead = task("C", day(12, 28), day(1, 8, 2027), estimated_hours=40)
        half = {"status": TaskStatus.IN_PROGRESS, "progress_pct": 50, "estimated_hours": 40}
        undated = task("B", None, None, **half)
        assert evm(past, undated)[0].spi == pytest.approx(1)
        # Se da por hecho que cabe en lo que queda del plan: al final está todo.
        complete, values = evm(past, undated, ahead)
        assert complete.spi == pytest.approx(1)
        assert values[-1] == complete.bac == 120
        # Y sin una sola fecha no hay con qué comparar, ni curva que dibujar.
        alone, values = evm(undated)
        assert (alone.spi, alone.pv, alone.scheduled_work, values) == (None, None, None, [])

    def test_planned_curve_meets_what_is_known(self) -> None:
        """Lo hecho y lo previsto van sobre los mismos días: a ninguna línea le falta un punto."""
        analysis = analyze(
            project((task("A", day(12, 7), day(1, 22, 2027), estimated_hours=40),)), seed_name="p"
        )
        assert analysis.evm is not None
        known = [day(12, 5), day(12, 13), day(12, 21)]
        curve = {
            p.date: p.planned_value for p in planned_curve(analysis.network, analysis.evm, known)
        }
        assert {*known, TODAY} <= curve.keys()
        # Antes de empezar no tocaba nada; hoy, lo mismo que dice la cifra; al final, todo.
        assert curve[day(12, 5)] == curve[day(12, 7)] == 0
        assert curve[TODAY] == pytest.approx(analysis.evm.pv, abs=0.01)
        assert curve[max(curve)] == 40 and max(curve) == day(1, 22, 2027)
        ahead = sorted(d for d in curve if d >= TODAY)
        assert {(b - a).days for a, b in pairwise(ahead[:-1])} == {7}

    def test_projected_overrun_reaches_the_health(self) -> None:
        cheap = self._analysis(spent=5000).health.dimension(HealthDimension.BUDGET)
        costly = self._analysis(spent=7600).health.dimension(HealthDimension.BUDGET)
        assert cheap is not None and costly is not None
        assert cheap.status is HealthStatus.GREEN
        # CPI 0,79 → EAC 10.133 € → +27 %.
        assert costly.status is HealthStatus.RED
        assert "27\u00a0%" in costly.reasons[-1].text

    def test_inferred_progress_does_not_project_cost(self) -> None:
        analysis = analyze(
            project(
                (
                    task(
                        "A",
                        day(12, 14),
                        day(12, 28),
                        status=TaskStatus.IN_PROGRESS,
                        estimated_hours=40,
                        actual_hours=20,
                    ),
                ),
                budget=(BudgetRow(item="Dev", planned_amount=1000, actual_amount=900),),
            ),
            seed_name="p",
        )
        assert analysis.evm is not None and not analysis.evm.progress_is_declared
        assert analysis.data.eac_variance_pct is None


class TestMetrics:
    def test_counts(self) -> None:
        metrics = analyze(
            project(
                (
                    done("A", day(12, 1), day(12, 4), day(12, 4)),
                    done("B", day(12, 1), day(12, 4), day(12, 9)),
                    task("C", day(12, 7), day(12, 18), critical=True, owner="Ana"),
                    task(
                        "D",
                        day(12, 21),
                        day(12, 30),
                        status=TaskStatus.BLOCKED,
                        blocked_since=day(12, 14),
                    ),
                    task("M", None, day(12, 20), milestone=True),
                    task("X", day(12, 1), day(12, 2), status=TaskStatus.CANCELLED),
                ),
                resources=(ResourceRow(resource="Ana", allocation_pct=120),),
            ),
            seed_name="p",
        ).metrics
        expected = {
            "tasks_total": 4,
            "tasks_done": 2,
            "tasks_open": 2,
            "tasks_overdue": 1,
            "tasks_overdue_critical": 1,
            "tasks_blocked": 1,
            "tasks_unassigned": 1,
            "tasks_due_7d": 1,
            "done_on_time": 1,
            "done_late": 1,
            "oldest_block_days": 10,
            "milestones_overdue": 1,
            "overallocated_people": 1,
        }
        assert {k: metrics[k] for k in expected} == expected

    def test_empty_project_has_no_plan_metrics(self) -> None:
        """Cero tareas vencidas y "no hay plan" no son lo mismo."""
        metrics = analyze(project(()), seed_name="p").metrics
        assert metrics["tasks_overdue"] is None
        assert metrics["spi" if "spi" in metrics else "pv"] is None

    def test_register_metrics_need_a_register(self) -> None:
        assert analyze(project(()), seed_name="p").metrics["issues_open"] is None
        items = (
            RegisterRow(
                item_id="D1",
                kind=RegisterKind.DECISION,
                title="d",
                status=RegisterStatus.OPEN,
                raised_on=day(12, 4),
                due_date=day(12, 20),
            ),
        )
        metrics = analyze(project((), register=items), seed_name="p").metrics
        assert metrics["issues_open"] == 0
        assert metrics["decisions_overdue"] == 1
        assert metrics["oldest_decision_days"] == 20

    def test_portfolio_aggregation(self) -> None:
        total = aggregate_metrics(
            [
                {"ev": 100, "pv": 100, "oldest_block_days": 3, "delay_probability": 20},
                {"ev": 50, "pv": 100, "oldest_block_days": 9, "delay_probability": 60},
                {"ev": None, "pv": None, "oldest_block_days": None, "delay_probability": None},
            ]
        )
        assert (total["ev"], total["pv"]) == (150, 200)
        assert total["oldest_block_days"] == 9
        assert total["delay_probability"] == 40
        assert total["bac"] is None


class TestCatalog:
    def test_every_builtin_formula_is_valid(self) -> None:
        kpis = builtin_kpis()
        assert len(kpis) >= 20
        assert all(k.name and k.description and k.category for k in kpis.values())

    def test_simulated_kpis_are_labelled_as_predictions(self) -> None:
        kpis = builtin_kpis()
        assert kpis["delay_probability"].claim is ClaimType.PREDICTION
        assert kpis["spi"].claim is ClaimType.FACT

    def test_direction_drives_the_colour(self) -> None:
        spi, blocked = builtin_kpis()["spi"], builtin_kpis()["blocked"]
        assert spi.status(1.02) is HealthStatus.GREEN
        assert spi.status(0.75) is HealthStatus.RED
        assert blocked.status(0) is HealthStatus.GREEN
        assert blocked.status(7) is HealthStatus.RED
        assert spi.status(None) is HealthStatus.UNKNOWN
        assert builtin_kpis()["throughput"].status(3) is None

    def test_a_new_kpi_is_born_with_history(self) -> None:
        kpi = build_kpi(
            {
                "key": "x",
                "name": "Coste por tarea",
                "formula": "ac / tasks_done",
                "direction": "down",
            },
            is_custom=True,
        )
        result = kpi_value(
            kpi,
            {"ac": 900, "tasks_done": 3},
            [
                ("2026-W50", {"ac": 400, "tasks_done": 1}),
                ("2026-W51", {"ac": 800, "tasks_done": 2}),
            ],
        )
        assert result.value == 300
        assert result.previous == 400
        assert result.is_improving is True
        assert [v for _, v in result.series] == [400, 400, 300]

    def test_the_change_only_counts_the_projects_that_were_there(self) -> None:
        cost = builtin_kpis()["blocked"]
        past = [("2026-W51", {"tasks_blocked": 3.0})]
        result = kpi_value(cost, {"tasks_blocked": 9.0}, past, same={"tasks_blocked": 2.0})
        assert (result.value, result.previous, result.delta) == (9, 3, -1)
        assert result.is_improving is True


@pytest.mark.parametrize(
    ("counts", "whole"),
    [
        # El arranque de una cartera, proyecto a proyecto.
        ([1, 1, 4, 5, 6, 6, 6, 6, 7, 7], "...xxxxxxx"),
        # El día que se crean siete de golpe, y un mes después.
        ([7, 7, 7, 7, 7, 7, 14], "xxxxxxx"),
        ([7, 7, 7, 7, 7, 14, 14, 14, 14], "xxxxxxxxx"),
        # Cuando ya son lo habitual, lo de antes no se compara con lo de ahora.
        ([7, 7, 14, 14, 14, 14], "..xxxx"),
        # Una semana después del primero se crea el segundo.
        ([1, 2], "xx"),
        # Una foto que se quedó a medias, y una semana sin ninguna.
        ([7, 7, 2, 7, 0, 7], "xx.x.x"),
        ([], ""),
    ],
)
def test_weeks_are_compared_with_what_is_usual(counts: list[int], whole: str) -> None:
    assert "".join("x" if w else "." for w in comparable_weeks(counts)) == whole


def test_as_of_is_part_of_the_project() -> None:
    assert project(()).as_of == TODAY
