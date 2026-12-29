"""Lectura de frases en español: fechas, gráficos, KPIs y planes."""

from __future__ import annotations

import datetime as dt
import re

import pytest

from app.assistant import spanish
from app.assistant.kpi_design import draft_kpi
from app.assistant.kpi_words import NotUnderstoodError
from app.assistant.plans import (
    Outline,
    PlanTask,
    dates_in,
    outline_from_template,
    schedule_outline,
)
from app.charts.suggest import suggest_chart, unread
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
    ("text", "x", "filters"),
    [
        ("incidencias cerradas por mes", "closed_on", {"open": [False]}),
        ("tareas críticas por responsable", "owner", {"critical": [True]}),
        ("riesgos sin plan de mitigación por categoría", "category", {"mitigated": [False]}),
        ("riesgos abiertos por categoría", "category", {"status": ["OPEN", "MITIGATING"]}),
        ("tareas en curso por fase", "phase", {"status": ["IN_PROGRESS"]}),
        ("tareas abiertas por responsable", "owner", {"open": [True]}),
        ("tareas vencidas por proyecto", "project", {"overdue": [True]}),
        ("tareas vencidas con su responsable en barras", "owner", {"overdue": [True]}),
        ("riesgos altos por categoría", "category", {"exposure": [6]}),
        ("próximos hitos por proyecto", "project", {"open": [True]}),
        ("estado de las tareas de Marta", "status", {"owner": ["Marta Ruiz"]}),
        ("tareas terminadas por semana en los últimos 2 meses", "actual_end", {"actual_end": [60]}),
        ("gasto mensual en tabla", "period", {}),
        ("proyectos por cliente", "client", {}),
        ("personas por rol", "role", {}),
    ],
)
def test_a_chart_uses_every_word(text: str, x: str, filters: dict[str, list[object]]) -> None:
    kpis, people = builtin_kpis(), ["Marta Ruiz"]
    spec = suggest_chart(text, kpis, people)
    assert spec is not None and spec.x is not None
    assert spec.x.field == x and {f.field: f.values for f in spec.filters} == filters
    assert unread(text, spec, kpis, known=people) == []


@pytest.mark.parametrize(
    ("text", "columns", "filters"),
    [
        ("tareas bloqueadas con su responsable", {"title", "owner"}, {"status"}),
        ("tareas bloqueadas con su fase y su responsable", {"phase", "owner"}, {"status"}),
        ("tareas vencidas de Marta", {"title", "delay_days"}, {"overdue", "owner"}),
        ("tareas críticas vencidas", {"title", "delay_days"}, {"overdue", "critical"}),
        ("hitos de los próximos 30 días", {"title", "planned_end"}, {"open", "planned_end"}),
    ],
)
def test_a_list_shows_what_is_asked(text: str, columns: set[str], filters: set[str]) -> None:
    kpis, people = builtin_kpis(), ["Marta Ruiz"]
    spec = suggest_chart(text, kpis, people)
    assert spec is not None and spec.type == "list" and columns <= set(spec.columns)
    assert {f.field for f in spec.filters} == filters
    assert unread(text, spec, kpis, known=people) == []


@pytest.mark.parametrize(
    ("text", "kind", "x", "series"),
    [
        # El tiempo va siempre a lo largo, se diga antes o después.
        ("horas por persona y semana", "bar", "planned_end", "owner"),
        ("estado de las tareas por fase", "hbar", "phase", "status"),
        ("matriz de riesgos críticos", "heatmap", "impact", "probability"),
        ("tarta de riesgos sin plan de mitigación", "share", "status", None),
        ("tareas abiertas por mes", "area", "date", None),
        ("tareas terminadas por semana acumuladas", "line", "actual_end", None),
        # «Frente a» no pide una nube de puntos si la galería ya lo compara de otro modo.
        ("horas reales frente a estimadas por fase", "hbar", "phase", None),
    ],
)
def test_a_chart_has_the_shape_that_is_asked(
    text: str, kind: str, x: str, series: str | None
) -> None:
    kpis = builtin_kpis()
    spec = suggest_chart(text, kpis)
    assert spec is not None and spec.x is not None and unread(text, spec, kpis) == []
    assert (spec.type, spec.x.field, spec.series and spec.series.field) == (kind, x, series)


@pytest.mark.parametrize(
    ("text", "missed"),
    [
        ("riesgos por fase", ["fase"]),
        ("coste por persona", ["persona"]),
        ("tareas de Luis por estado", ["Luis"]),
        ("Quiero ver un gráfico de barras con las tareas por estado", []),
        ("evolución del avance por proyecto", []),
        ("incidencias abiertas por semana", []),
        ("matriz de riesgos", []),
    ],
)
def test_a_chart_says_what_it_left_out(text: str, missed: list[str]) -> None:
    kpis = builtin_kpis()
    spec = suggest_chart(text, kpis)
    assert spec is not None and unread(text, spec, kpis) == missed


@pytest.mark.parametrize(
    ("text", "formula", "direction"),
    [
        ("porcentaje de tareas bloqueadas", "100 * tasks_blocked / tasks_open", "down"),
        ("coste por hora trabajada", "ac / actual_hours", "down"),
        ("Coste medio de cada tarea terminada", "ac / tasks_done", "down"),
        ("coste medio de las tareas cerradas", "ac / tasks_done", "down"),
        ("tasa de entregas a tiempo", "100 * done_on_time / (done_on_time + done_late)", "up"),
        ("% del presupuesto gastado", "100 * ac / bac", "down"),
        ("tareas cerradas por persona", "tasks_done / team_size", "up"),
        ("horas reales entre horas estimadas", "actual_hours / estimated_hours", "down"),
        ("horas reales frente a las estimadas", "actual_hours / estimated_hours", "down"),
        ("porcentaje de horas reales", "100 * actual_hours / estimated_hours", "down"),
        ("tareas bloqueadas sobre las abiertas", "tasks_blocked / tasks_open", "down"),
        ("tareas bloqueadas sobre el total", "tasks_blocked / tasks_total", "down"),
        ("Riesgos abiertos por cada diez tareas", "10 * risks_open / tasks_total", "down"),
        (
            "decisiones y cambios pendientes por cada 10 tareas abiertas",
            "10 * (decisions_pending + changes_open) / tasks_open",
            "down",
        ),
        ("horas pendientes por persona", "(planned_work - earned_work) / team_size", "down"),
        ("presupuesto que queda por gastar", "bac - ac", "up"),
        ("% del presupuesto disponible", "100 * (bac - ac) / bac", "up"),
        ("diferencia entre el presupuesto y el coste real", "bac - ac", "up"),
        ("valor ganado menos coste real", "ev - ac", "up"),
        ("Quiero medir las tareas críticas vencidas", "tasks_overdue_critical", "down"),
        ("tareas cerradas con retraso", "done_late", "down"),
        ("tareas terminadas por semana", "done_last_28d / 4", "up"),
        ("tiempo medio de resolución de incidencias", "issue_resolution_days", "down"),
        (
            "porcentaje de incidencias resueltas",
            "100 * (issues_total - issues_open) / issues_total",
            "up",
        ),
        ("probabilidad de retraso", "delay_probability", "down"),
        ("asignación media del equipo", "avg_allocation_pct", "up"),
    ],
)
def test_kpis(text: str, formula: str, direction: str) -> None:
    draft = draft_kpi(text)
    assert (draft.formula, draft.direction) == (formula, direction)
    parse_formula(draft.formula, metric_catalog())


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("satisfacción del cliente", "ninguna métrica"),
        ("coste de cada cliente nuevo", "No sé medir «cliente nuevo»"),
        ("tareas de Marta vencidas", "No sé medir «Marta»"),
        ("tareas no bloqueadas", "No sé medir «no»"),
        ("tareas críticas bloqueadas", "ningún dato de «tareas críticas bloqueadas»"),
        ("coste por semana", "ningún dato de «coste por semana»"),
        ("horas de tareas bloqueadas", "relación hay entre «horas» y «tareas"),
        ("horas y coste", "no se miden en lo mismo"),
        ("porcentaje de personas", "¿Qué porcentaje?"),
        ("coste por hora y por persona", "Solo sé dividir una vez"),
        ("", "ninguna métrica"),
    ],
)
def test_a_kpi_that_is_not_understood_is_not_guessed(text: str, why: str) -> None:
    """Proponer otra cosa con el nombre que ha escrito la persona sería peor que no saber."""
    with pytest.raises(NotUnderstoodError, match=re.escape(why)):
        draft_kpi(text)


def test_a_kpi_reads_its_name_unit_and_target() -> None:
    draft = draft_kpi("Quiero el coste medio de cada tarea terminada, con un objetivo de 12.000 €")
    assert (draft.name, draft.unit, draft.target) == (
        "Coste medio de cada tarea terminada",
        "currency",
        12000,
    )
    assert draft.description == "Coste real (AC) entre tareas terminadas."
    late = draft_kpi("Porcentaje de tareas vencidas (objetivo: 7,5 %)")
    assert (late.unit, late.target) == ("pct", 7.5)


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
