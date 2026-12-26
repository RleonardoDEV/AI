"""Capa semántica: lo que se calcula, lo que se rechaza y lo que se avisa."""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.charts.describe import describe_chart
from app.charts.engine import run_chart
from app.charts.fields import datasets
from app.charts.library import chart_library, dashboard_templates
from app.charts.result import ChartData
from app.charts.rows import ChartSource, ProjectSlice, display_names
from app.charts.spec import ChartError, ChartSpec
from app.intelligence.analysis import analyze
from app.intelligence.kpi.catalog import builtin_kpis
from app.models import Project, ProjectSnapshot
from app.schemas.domain import (
    BudgetRow,
    ClaimType,
    HealthStatus,
    Level,
    RiskRow,
    RiskStatus,
    TaskStatus,
)
from tests.factories import TODAY, day, done, project, task


def _slice(name: str, *, currency: str = "EUR", history: Any = (), **data: Any) -> ProjectSlice:
    tasks = data.pop("tasks", (task("A", day(12, 21), day(12, 31), owner="Ana"),))
    row = Project(
        id=uuid.uuid4(), tenant_id=uuid.uuid4(), code=name[:4].upper(), name=name, currency=currency
    )
    return ProjectSlice(row, analyze(project(tasks, **data), seed_name=name), history)


def _source(*slices: ProjectSlice) -> ChartSource:
    names = display_names(s.project for s in slices)
    return ChartSource(TODAY, slices, names, builtin_kpis())


def _run(source: ChartSource, **spec: Any) -> ChartData:
    return run_chart(ChartSpec.model_validate(spec), source)


def _table(chart: ChartData) -> dict[str, dict[str, float | None]]:
    """{serie: {categoría: valor}}, para comparar sin depender del orden."""
    return {
        s.label: {
            c.label.replace("\u00a0", " "): v
            for c, v in zip(chart.categories, s.values, strict=True)
        }
        for s in chart.series
    }


@pytest.fixture
def one() -> ChartSource:
    tasks = (
        done(
            "A",
            day(12, 1),
            day(12, 4),
            day(12, 4),
            owner="Ana",
            estimated_hours=30,
            actual_hours=36,
        ),
        task(
            "B",
            day(12, 7),
            day(12, 18),
            owner="Ana",
            estimated_hours=40,
            status=TaskStatus.IN_PROGRESS,
            progress_pct=50,
        ),
        task("C", day(12, 21), day(1, 8, 2027), owner="Beto", estimated_hours=60),
        task(
            "D", day(1, 11, 2027), day(1, 15, 2027), estimated_hours=20, status=TaskStatus.CANCELLED
        ),
        task("H", None, day(1, 29, 2027), title="Entrega", milestone=True),
    )
    return _source(_slice("Portal", tasks=tasks))


# ── Agrupar y agregar ───────────────────────────────────────────────────────
def test_counts_match_the_task_metrics(one: ChartSource) -> None:
    """Un gráfico y un KPI sobre lo mismo no pueden dar números distintos."""
    chart = _run(one, type="bar", dataset="tasks", x={"field": "owner"})
    assert _table(chart) == {"Tareas": {"Ana": 2, "Beto": 1}}
    assert chart.row_count == one.slices[0].analysis.metrics["tasks_total"]
    assert "sin canceladas" in chart.source


def test_cancelled_tasks_appear_when_asked_by_status(one: ChartSource) -> None:
    chart = _run(one, type="share", dataset="tasks", x={"field": "status"})
    assert {c.label: c.tone for c in chart.categories} == {
        "Terminada": "good",
        "En curso": "info",
        "Pendiente": "muted",
        "Cancelada": "muted",
    }


def test_sum_and_breakdown(one: ChartSource) -> None:
    chart = _run(
        one,
        type="hbar",
        dataset="tasks",
        x={"field": "owner"},
        series={"field": "status"},
        measures=[{"field": "remaining_hours", "agg": "sum"}],
        filters=[{"field": "open", "values": [True]}],
    )
    assert _table(chart) == {
        "En curso": {"Beto": 0, "Ana": 20},
        "Pendiente": {"Beto": 60, "Ana": 0},
    }
    # De mayor a menor, y las horas pendientes son una deducción, no un hecho.
    assert [c.label for c in chart.categories] == ["Beto", "Ana"]
    assert chart.claim is ClaimType.INFERENCE
    assert chart.subtitle == "Abiertas"
    assert chart.title == "Horas pendientes por responsable y estado"


def test_time_axis_keeps_empty_weeks() -> None:
    tasks = (
        done("A", day(11, 2), day(11, 6), day(11, 6)),
        done("B", day(11, 23), day(11, 27), day(11, 27)),
    )
    source = _source(_slice("Portal", tasks=tasks))
    spec = {"type": "bar", "dataset": "tasks", "x": {"field": "actual_end", "grain": "week"}}
    chart = _run(source, **spec)
    assert _table(chart) == {"Tareas": {"2 nov": 1, "9 nov": 0, "16 nov": 0, "23 nov": 1}}
    assert _run(source, **spec, cumulative=True).series[0].values == [1, 1, 1, 2]


def test_rows_without_date_are_reported_not_hidden(one: ChartSource) -> None:
    chart = _run(one, type="line", dataset="tasks", x={"field": "actual_end"})
    assert chart.notes == ["2 de 3 tareas no tienen «fin real»."]


def test_months_without_spending_are_unknown_not_zero() -> None:
    budget = (
        BudgetRow(
            item="Dic", category="Personal", period="2026-12", planned_amount=100, actual_amount=90
        ),
        BudgetRow(item="Ene", category="Personal", period="2027-01", planned_amount=200),
    )
    chart = _run(
        _source(_slice("Portal", budget=budget)),
        type="bar",
        dataset="budget",
        x={"field": "period"},
        measures=[{"field": "planned_amount"}, {"field": "actual_amount"}],
    )
    assert _table(chart) == {
        "Presupuesto": {"dic 2026": 100, "ene 2027": 200},
        "Gasto real": {"dic 2026": 90, "ene 2027": None},
    }


def test_ratios_are_recomputed_not_averaged() -> None:
    """El CPI de la cartera es EV total entre AC total, no la media de los CPI."""
    tasks = (
        task(
            "A",
            day(12, 14),
            day(12, 31),
            estimated_hours=10,
            status=TaskStatus.IN_PROGRESS,
            progress_pct=50,
        ),
    )
    small = _slice(
        "Chico", tasks=tasks, budget=(BudgetRow(item="x", planned_amount=100, actual_amount=100),)
    )
    large = _slice(
        "Grande", tasks=tasks, budget=(BudgetRow(item="x", planned_amount=1000, actual_amount=250),)
    )
    chart = _run(_source(small, large), type="stat", dataset="projects", measures=[{"kpi": "cpi"}])
    assert chart.stat is not None
    assert chart.stat.value == pytest.approx((50 + 500) / (100 + 250), abs=1e-3)


# ── Histórico ───────────────────────────────────────────────────────────────
def _snapshots(values: Sequence[float], metric: str = "tasks_blocked") -> list[ProjectSnapshot]:
    monday = TODAY - dt.timedelta(days=TODAY.weekday())
    return [
        ProjectSnapshot(
            iso_week=f"w{i}",
            taken_on=monday - dt.timedelta(days=7 * (len(values) - i) - 4),
            metrics={metric: value},
            health={"overall": "GREEN"},
        )
        for i, value in enumerate(values)
    ]


def test_history_ends_today_and_adds_projects() -> None:
    source = _source(
        _slice("Uno", history=_snapshots([1, 2])), _slice("Dos", history=_snapshots([3, 4]))
    )
    chart = _run(
        source,
        type="line",
        dataset="history",
        x={"field": "date"},
        measures=[{"field": "tasks_blocked"}],
    )
    assert chart.series[0].values == [4, 6, 0]
    by_project = _run(
        source,
        type="line",
        dataset="history",
        x={"field": "date"},
        series={"field": "project"},
        measures=[{"field": "tasks_blocked"}],
    )
    assert {s.label: s.values for s in by_project.series} == {"Uno": [1, 2, 0], "Dos": [3, 4, 0]}


def test_weeks_with_few_projects_do_not_draw_a_fake_jump() -> None:
    source = _source(
        _slice("Uno", history=_snapshots([5, 5, 5])), _slice("Dos", history=_snapshots([7, 7]))
    )
    chart = _run(
        source,
        type="area",
        dataset="history",
        x={"field": "date"},
        measures=[{"field": "tasks_blocked"}],
    )
    assert chart.series[0].values == [12, 12, 0]
    assert chart.notes == []


def test_creating_projects_does_not_erase_the_past() -> None:
    old = [_slice(f"Viejo {n}", history=_snapshots([2, 3, 4])) for n in range(3)]
    new = [_slice(f"Nuevo {n}") for n in range(7)]
    chart = _run(
        _source(*old, *new),
        type="line",
        dataset="history",
        x={"field": "date"},
        measures=[{"field": "tasks_blocked"}],
    )
    assert chart.series[0].values == [6, 9, 12, 0]
    assert chart.notes == ["No siempre son los mismos proyectos: 3 al principio y 10 al final."]


def test_a_new_project_is_not_a_change_for_the_worse() -> None:
    stuck = task("A", day(12, 21), day(12, 31), status=TaskStatus.BLOCKED)
    source = _source(_slice("Viejo", history=_snapshots([1])), _slice("Nuevo", tasks=(stuck,)))
    stat = _run(source, type="stat", dataset="projects", measures=[{"kpi": "blocked"}]).stat
    assert stat is not None
    # Hoy hay una, la del nuevo. En el de siempre había una y ya no hay ninguna.
    assert (stat.value, stat.previous, stat.delta) == (1, 1, -1)


def test_stat_brings_trend_status_and_direction() -> None:
    source = _source(_slice("Uno", history=_snapshots([2, 3])))
    chart = _run(source, type="stat", dataset="projects", measures=[{"kpi": "blocked"}])
    assert chart.stat is not None
    assert (chart.stat.value, chart.stat.previous, chart.stat.delta) == (0, 3, -3)
    assert chart.stat.direction == "down"
    assert chart.stat.status is HealthStatus.GREEN
    assert [p.value for p in chart.stat.trend] == [2, 3, 0]


# ── Colores ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("measures", "slots"),
    [
        # Lo gastado es del mismo color junto al presupuesto que junto al valor ganado.
        ([{"field": "bac"}, {"field": "ac"}], [0, 2]),
        ([{"field": "ev"}, {"field": "pv"}, {"field": "ac"}], [1, 0, 2]),
        # Dos que querrían el mismo, y una sin color propio.
        ([{"field": "pv"}, {"field": "bac"}, {"kpi": "eac"}], [0, 1, 2]),
        ([{"field": "ac"}], [0]),
    ],
)
def test_each_amount_keeps_its_colour(measures: list[dict[str, str]], slots: list[int]) -> None:
    chart = _run(
        _source(_slice("Uno"), _slice("Dos")),
        type="hbar",
        dataset="projects",
        x={"field": "project"},
        measures=measures,
    )
    assert [s.slot for s in chart.series] == slots


def test_filtering_does_not_repaint_the_remaining_projects() -> None:
    source = _source(*(_slice(name) for name in ("Alfa", "Beta", "Gamma")))
    spec: dict[str, Any] = {
        "type": "bar",
        "dataset": "tasks",
        "x": {"field": "status"},
        "series": {"field": "project"},
    }
    full = {s.label: s.slot for s in _run(source, **spec).series}
    assert full == {"Alfa": 0, "Beta": 1, "Gamma": 2}
    # Por filtro del gráfico y también por selección de proyectos en el panel.
    filtered = _run(
        source, **spec, filters=[{"field": "project", "op": "not_in", "values": ["Alfa"]}]
    )
    scoped = _run(dataclasses.replace(source, slices=source.slices[1:]), **spec)
    for chart in (filtered, scoped):
        assert {s.label: s.slot for s in chart.series} == {"Beta": 1, "Gamma": 2}


def test_too_many_series_are_folded_without_losing_the_total() -> None:
    tasks = tuple(
        task(f"T{i}", day(12, 21), day(12, 31), owner=f"Persona {i:02d}") for i in range(12)
    )
    chart = _run(
        _source(_slice("Portal", tasks=tasks)),
        type="bar",
        dataset="tasks",
        x={"field": "project"},
        series={"field": "owner"},
    )
    assert len(chart.series) == 8
    assert (chart.series[-1].label, chart.series[-1].tone) == ("Otros (5)", "muted")
    assert sum(s.values[0] or 0 for s in chart.series) == 12
    assert len({s.slot for s in chart.series[:-1]}) == 7


def test_projects_with_the_same_name_stay_apart() -> None:
    first, second = _slice("Portal"), _slice("Portal")
    second.project.code = "POR2"
    chart = _run(_source(first, second), type="bar", dataset="tasks", x={"field": "project"})
    assert {c.label for c in chart.categories} == {"Portal (PORT)", "Portal (POR2)"}


def test_risk_matrix_shows_the_whole_scale() -> None:
    risks = (
        RiskRow(
            risk_id="R1",
            description="x",
            probability=Level.HIGH,
            impact=Level.HIGH,
            status=RiskStatus.OPEN,
        ),
        RiskRow(
            risk_id="R2",
            description="x",
            probability=Level.LOW,
            impact=Level.HIGH,
            status=RiskStatus.CLOSED,
        ),
    )
    chart = run_chart(chart_library()["risk_matrix"].spec, _source(_slice("Portal", risks=risks)))
    assert [c.label for c in chart.categories] == ["Bajo", "Medio", "Alto"]
    assert {s.label: s.values for s in chart.series} == {
        "Alta": [0, 0, 1],
        "Media": [0, 0, 0],
        "Baja": [0, 0, 0],
    }


# ── Listas ──────────────────────────────────────────────────────────────────
def test_list_orders_by_date_and_says_what_is_missing(one: ChartSource) -> None:
    chart = _run(
        one,
        type="list",
        dataset="tasks",
        columns=["title", "status", "planned_end"],
        limit=2,
        order_by="planned_end",
        descending=True,
    )
    assert [[c.label or c.value for c in row] for row in chart.rows] == [
        ["Tarea C", "Pendiente", "2027-01-08"],
        ["Tarea B", "En curso", "2026-12-18"],
    ]
    assert chart.notes == ["Se muestran 2 de 3 tareas."]


def test_relative_dates_move_with_the_calendar(one: ChartSource) -> None:
    spec: dict[str, Any] = {
        "type": "list",
        "dataset": "tasks",
        "columns": ["title"],
        "filters": [{"field": "planned_end", "op": "next_days", "values": [20]}],
    }
    assert [r[0].value for r in _run(one, **spec).rows] == ["Tarea C"]
    later = dataclasses.replace(one, today=day(1, 20, 2027))
    assert _run(later, **spec).is_empty


# ── Lo que se rechaza ───────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ({"type": "bar", "dataset": "taks", "x": {"field": "owner"}}, "¿Querías decir «tasks»?"),
        ({"type": "bar", "dataset": "tasks", "x": {"field": "ownr"}}, "¿Querías decir «owner»?"),
        ({"type": "bar", "dataset": "tasks", "x": {"field": "actual_hours"}}, "úsala como medida"),
        ({"type": "bar", "dataset": "tasks"}, "por qué se agrupa"),
        ({"type": "line", "dataset": "tasks", "x": {"field": "owner"}}, "necesita fechas"),
        (
            {
                "type": "bar",
                "dataset": "tasks",
                "x": {"field": "owner"},
                "measures": [{"field": "actual_hours"}, {"field": "delay_days"}],
            },
            "unidades distintas",
        ),
        (
            {
                "type": "bar",
                "dataset": "tasks",
                "x": {"field": "owner"},
                "measures": [{"field": "progress_pct", "agg": "sum"}],
            },
            "usa la media",
        ),
        (
            {
                "type": "bar",
                "dataset": "tasks",
                "x": {"field": "owner"},
                "measures": [{"kpi": "spi"}],
            },
            "Los KPIs se representan sobre",
        ),
        (
            {
                "type": "bar",
                "dataset": "projects",
                "x": {"field": "project"},
                "measures": [{"kpi": "sp"}],
            },
            "No existe el KPI",
        ),
        (
            {
                "type": "bar",
                "dataset": "tasks",
                "x": {"field": "owner"},
                "filters": [{"field": "status", "values": ["HECHA"]}],
            },
            "no es un valor de «Estado»",
        ),
        (
            {
                "type": "bar",
                "dataset": "tasks",
                "x": {"field": "owner"},
                "filters": [{"field": "owner", "op": "gte", "values": [3]}],
            },
            "no se puede aplicar",
        ),
        ({"type": "heatmap", "dataset": "risks", "x": {"field": "impact"}}, "filas y columnas"),
        (
            {
                "type": "share",
                "dataset": "projects",
                "x": {"field": "project"},
                "measures": [{"kpi": "spi"}],
            },
            "se reparte en partes",
        ),
        (
            {
                "type": "scatter",
                "dataset": "projects",
                "x": {"field": "project"},
                "measures": [{"kpi": "spi"}],
            },
            "necesita dos medidas",
        ),
    ],
)
def test_senseless_charts_explain_why(one: ChartSource, spec: dict[str, Any], message: str) -> None:
    with pytest.raises(ChartError, match=".*") as caught:
        _run(one, **spec)
    assert message in str(caught.value)


def test_amounts_in_different_currencies_are_never_added() -> None:
    rows = (BudgetRow(item="x", planned_amount=100),)
    source = _source(_slice("Uno", budget=rows), _slice("Dos", currency="USD", budget=rows))
    spec: dict[str, Any] = {
        "type": "bar",
        "dataset": "budget",
        "x": {"field": "category"},
        "measures": [{"field": "planned_amount"}],
    }
    with pytest.raises(ChartError, match="monedas distintas"):
        _run(source, **spec)
    only = _run(source, **spec, filters=[{"field": "project", "values": ["Dos"]}])
    assert only.currency == "USD"


# ── Catálogo ────────────────────────────────────────────────────────────────
def test_every_library_chart_and_template_is_valid(one: ChartSource) -> None:
    empty = ChartSource(TODAY, (), {}, builtin_kpis())
    specs = [c.spec for c in chart_library().values()]
    specs += [w.spec for t in dashboard_templates().values() for w in t.widgets]
    for spec in specs:
        assert run_chart(spec, one).title
        assert run_chart(spec, empty).is_empty or spec.type == "stat"


def test_rows_only_use_declared_fields(one: ChartSource) -> None:
    """Un campo del catálogo que ninguna fila trae daría un gráfico vacío."""
    from app.charts.rows import build_rows

    extra = {"delay_probability", "blocked_reason"}
    for dataset in datasets().values():
        for row in build_rows(dataset.key, one)[:1]:
            missing = dataset.fields.keys() - row.keys()
            assert missing <= extra, (dataset.key, missing)


# ── Contado en una frase ────────────────────────────────────────────────────
def _told(source: ChartSource, **spec: Any) -> str:
    return describe_chart(_run(source, title="Gráfico", **spec)).replace("\u00a0", " ")


def test_a_ranking_names_the_largest_and_counts_the_rest(one: ChartSource) -> None:
    status = {"type": "share", "dataset": "tasks", "x": {"field": "status"}}
    assert _told(one, **status) == (
        "Gráfico: Terminada (1), En curso (1), Pendiente (1) y 1 valor más."
    )
    owner = {"type": "hbar", "dataset": "tasks", "x": {"field": "owner"}}
    assert _told(one, **owner) == "Gráfico: Ana (2) y Beto (1)."
    hours: dict[str, Any] = {
        "series": {"field": "status"},
        "measures": [{"field": "remaining_hours", "agg": "sum"}],
        "filters": [{"field": "open", "values": [True]}],
    }
    assert _told(one, **owner, **hours) == (
        "Gráfico: Beto (60 h) y Ana (20 h). Por estado: En curso (20 h) y Pendiente (60 h)."
    )


def test_two_measures_name_the_largest_and_the_latest_with_both() -> None:
    def line(month: int, category: str, planned: float, actual: float | None) -> BudgetRow:
        return BudgetRow(
            item=f"{category} {month}",
            category=category,
            period=f"2026-{month}",
            planned_amount=planned,
            actual_amount=actual,
        )

    budget = (
        line(10, "Equipo", 1000, 1200),
        line(11, "Equipo", 1000, 900),
        line(11, "Nube", 300, 400),
        line(12, "Nube", 500, None),
    )
    source = _source(_slice("Uno", budget=budget))
    library = chart_library()
    by_category = library["budget_by_category"].spec.model_dump(exclude={"title"})
    assert _told(source, **by_category) == (
        "Gráfico: Presupuesto (2800 €) y Gasto real (2500 €). Lo mayor, Equipo: 2000 € y 2100 €."
    )
    # De diciembre hay presupuesto pero todavía no gasto: lo último es noviembre.
    by_month = library["budget_by_month"].spec.model_dump(exclude={"title"})
    assert _told(source, **by_month) == (
        "Gráfico: Presupuesto (2800 €) y Gasto real (2500 €). Lo último, nov 2026: 1300 € y 1300 €."
    )


def test_weekly_photographs_are_never_added_up() -> None:
    """Tres semanas con 4 tareas bloqueadas son 4, no 12."""
    source = _source(
        _slice("Uno", history=_snapshots([1, 2])), _slice("Dos", history=_snapshots([3, 7]))
    )
    weekly: dict[str, Any] = {
        "dataset": "history",
        "x": {"field": "date"},
        "measures": [{"field": "tasks_blocked"}],
    }
    for kind in ("line", "area", "bar"):
        assert _told(source, type=kind, **weekly) == "Gráfico: baja de 4 (7 dic) a 0 (21 dic)."
    # Con varias series, delante la que más se ha movido.
    text = _told(source, type="line", series={"field": "project"}, **weekly)
    assert text == (
        "Gráfico: Dos baja de 3 (7 dic) a 0 (21 dic); Uno baja de 1 (7 dic) a 0 (21 dic)."
    )
    still = _source(_slice("Uno", history=_snapshots([0, 0])))
    assert _told(still, type="line", **weekly) == "Gráfico: sigue en 0 entre 7 dic y 21 dic."


def test_a_count_by_week_tells_the_peak_and_the_latest() -> None:
    tasks = (
        done("A", day(12, 1), day(12, 4), day(12, 4)),
        done("B", day(12, 1), day(12, 4), day(12, 4)),
        done("C", day(12, 7), day(12, 11), day(12, 11)),
    )
    text = _told(
        _source(_slice("Uno", tasks=tasks)),
        type="bar",
        dataset="tasks",
        x={"field": "actual_end", "grain": "week"},
    )
    assert text == "Gráfico: el máximo, 2 (30 nov); lo último, 1 (7 dic)."


def test_lists_tables_and_matrices_say_what_is_inside(one: ChartSource) -> None:
    tasks: dict[str, Any] = {"type": "list", "dataset": "tasks", "order_by": "planned_end"}
    assert _told(one, columns=["status", "title"], limit=2, **tasks) == (
        "Gráfico: «Tarea A», «Tarea B» y 1 más."
    )
    two = _source(_slice("Uno", history=_snapshots([1])), _slice("Dos", history=_snapshots([1])))
    table = _told(
        two,
        type="table",
        dataset="projects",
        x={"field": "project"},
        measures=[{"field": "tasks_total"}, {"kpi": "progress"}],
    )
    # Los dos iguales: sin un «de 1 a 1».
    assert table == "Gráfico: tareas 1 en todos; avance 0 % en todos."
    level = {"probability": Level.HIGH, "impact": Level.MEDIUM, "status": RiskStatus.OPEN}
    risks = tuple(RiskRow(risk_id=f"R{i}", description="x", **level) for i in range(3))
    matrix = chart_library()["risk_matrix"].spec.model_dump(exclude={"title"})
    assert _told(_source(_slice("Uno", risks=risks)), **matrix) == (
        "Gráfico: el máximo, 3 (probabilidad: Alta; impacto: Medio)."
    )
    single = _source(_slice("Uno", risks=risks[:1]))
    assert _told(single, **matrix) == "Gráfico: 1 casilla con un solo elemento."


def test_an_empty_chart_says_so(one: ChartSource) -> None:
    risks = {"type": "hbar", "dataset": "risks", "x": {"field": "category"}}
    assert _told(one, **risks) == "Gráfico: sin datos."
