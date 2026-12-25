"""Lectura de frases en español: fechas, gráficos, KPIs y planes."""

from __future__ import annotations

import datetime as dt

import pytest

from app.assistant import spanish
from app.assistant.kpi_design import draft_kpi
from app.assistant.plans import (
    Outline,
    PlanTask,
    dates_in,
    outline_from_template,
    schedule_outline,
)
from app.charts.suggest import suggest_chart
from app.intelligence.kpi.catalog import builtin_kpis
from app.intelligence.kpi.formula import parse_formula
from app.intelligence.kpi.metrics import metric_catalog
from app.intelligence.rag.search import normalize
from app.intelligence.schedule.calendar import WorkCalendar
from tests.factories import TODAY


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("el 15 de enero", ["2027-01-15"]),
        ("mañana", ["2026-12-25"]),
        ("el lunes que viene", ["2026-12-28"]),
        ("15/01/2027", ["2027-01-15"]),
        ("en dos semanas", ["2027-01-07"]),
        ("el 3 de marzo de 2028", ["2028-03-03"]),
        ("a final de mes", ["2026-12-31"]),
        ("el 31 de febrero", []),
        ("sin fecha", []),
    ],
)
def test_dates(text: str, expected: list[str]) -> None:
    assert [str(d) for d in spanish.dates(normalize(text), TODAY)] == expected


def test_periods_and_lengths() -> None:
    period = spanish.period(normalize("del 11 al 22 de enero"), TODAY)
    assert period == (dt.date(2027, 1, 11), dt.date(2027, 1, 22))
    assert spanish.period("en febrero", TODAY) == (dt.date(2027, 2, 1), dt.date(2027, 2, 28))
    assert (spanish.duration("tres semanas"), spanish.workdays("tres semanas")) == (21, 15)
    assert spanish.percent("un 12,5 %") == 12.5


@pytest.mark.parametrize(
    ("text", "kind", "dataset", "field"),
    [
        ("tareas por responsable", "hbar", "tasks", "owner"),
        ("evolución del avance por proyecto", "line", "history", "date"),
        ("riesgos por probabilidad e impacto", "heatmap", "risks", "impact"),
        ("reparto de tareas por estado", "share", "tasks", "status"),
        ("tareas terminadas por semana", "bar", "tasks", "actual_end"),
        ("incidencias abiertas por semana", "area", "history", "date"),
    ],
)
def test_charts(text: str, kind: str, dataset: str, field: str) -> None:
    spec = suggest_chart(text, builtin_kpis(), ["Marta Ruiz"])
    assert spec is not None and spec.x is not None
    assert (spec.type, spec.dataset, spec.x.field) == (kind, dataset, field)


def test_a_chart_splits_by_everything_that_is_asked() -> None:
    """Se parece al «Estado de las tareas» de la galería, pero no es lo que se pide."""
    spec = suggest_chart("gráfico de tareas por responsable y estado", builtin_kpis())
    assert spec is not None and spec.x is not None and spec.series is not None
    assert (spec.x.field, spec.series.field) == ("owner", "status")


def test_chart_filters_by_person_and_admits_not_knowing() -> None:
    spec = suggest_chart("tareas de Marta por fase", builtin_kpis(), ["Marta Ruiz"])
    assert spec is not None and spec.filters[0].values == ["Marta Ruiz"]
    assert suggest_chart("asdf qwer", builtin_kpis(), []) is None


@pytest.mark.parametrize(
    ("text", "formula", "direction"),
    [
        ("porcentaje de tareas bloqueadas", "100 * tasks_blocked / tasks_open", "down"),
        ("coste por hora trabajada", "ac / actual_hours", "down"),
        ("tasa de entregas a tiempo", "100 * done_on_time / tasks_done", "up"),
        ("% del presupuesto gastado", "100 * ac / bac", "down"),
        ("tareas cerradas por persona", "tasks_done / team_size", "up"),
        ("horas reales entre horas estimadas", "actual_hours / estimated_hours", "down"),
    ],
)
def test_kpis(text: str, formula: str, direction: str) -> None:
    draft = draft_kpi(text)
    assert draft is not None and (draft.formula, draft.direction) == (formula, direction)
    parse_formula(draft.formula, metric_catalog())


def test_unknown_metric_is_not_guessed() -> None:
    assert draft_kpi("satisfacción del cliente") is None


@pytest.mark.parametrize(
    ("text", "name", "category"),
    [
        (
            "Quiero desarrollar una app móvil de reservas, lista en 3 meses",
            "Desarrollar una app móvil de reservas",
            "Desarrollo a medida",
        ),
        (
            "Organizar un congreso de medicina el 20 de mayo",
            "Organizar un congreso de medicina",
            "Eventos",
        ),
        (
            "Reforma integral de una oficina de 300 m2",
            "Reforma integral de una oficina de 300 m2",
            "Construcción",
        ),
        ("Mudanza a otra ciudad", "Mudanza a otra ciudad", "General"),
    ],
)
def test_plan_templates(text: str, name: str, category: str) -> None:
    outline = outline_from_template(text)
    assert (outline.name, outline.category) == (name, category)


def test_plan_dates_come_from_the_text() -> None:
    assert dates_in("listo el 20 de mayo", TODAY) == (None, dt.date(2027, 5, 20))
    assert dates_in("empezamos el 11 de enero", TODAY) == (dt.date(2027, 1, 11), None)
    assert dates_in("en 3 meses", TODAY)[1] is not None
    assert dates_in("sin prisa", TODAY) == (None, None)


def _outline(*tasks: PlanTask) -> Outline:
    return Outline(name="Prueba", tasks=list(tasks))


def test_plan_fits_the_requested_date_or_says_it_does_not() -> None:
    outline = outline_from_template("una web")
    calendar = WorkCalendar()
    fits = schedule_outline(
        outline, start=TODAY, target_end=dt.date(2027, 4, 30), calendar=calendar
    )
    assert max(t.end for t in fits.tasks) <= dt.date(2027, 4, 30) and not fits.notes
    tight = schedule_outline(
        outline, start=TODAY, target_end=dt.date(2027, 1, 7), calendar=calendar
    )
    assert "No cabe" in tight.notes[0]
    by_key = {t.task.key: t for t in fits.tasks}
    for item in fits.tasks:
        assert all(by_key[k].end <= item.start for k in item.task.after)
        assert calendar.is_workday(item.start) and calendar.is_workday(item.end)


def test_plan_survives_cycles_and_unknown_dependencies() -> None:
    """Un modelo puede equivocarse: el borrador sale igual y se corrige a mano."""
    draft = schedule_outline(
        _outline(
            PlanTask(key="A", title="Uno", days=2, after=["B"]),
            PlanTask(key="B", title="Dos", days=2, after=["A", "Z"]),
        ),
        start=TODAY,
        target_end=None,
        calendar=WorkCalendar(),
    )
    assert [t.task.after for t in draft.tasks] == [[], ["A"]]
