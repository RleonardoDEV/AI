"""Preguntas sobre algo concreto: un gráfico, un KPI, un objetivo o una alerta.

Son las que hace la propia interfaz desde cada menú («Preguntar al copiloto»), así que
se responden siempre, y sobre eso mismo: qué dice, qué hay detrás y qué se puede hacer.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from app.assistant.reading import QUOTED, Plan, Reading, Step, kpi_in, plain, quoted
from app.assistant.toolbox import ALL, ASKED_CHART
from app.assistant.tools.status import AttentionKind
from app.charts.library import chart_library
from app.charts.spec import ChartSpec
from app.charts.suggest import suggest_chart, unread
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.rag.search import normalize
from app.intelligence.warning.engine import warning_rules


# ── Qué hay detrás ──────────────────────────────────────────────────────────
def _actions(r: Reading, kind: AttentionKind | None = None, count: int = 2) -> Step:
    """Lo más urgente de un tipo, cada asunto con su siguiente paso."""
    args = {**r.scope, "kind": kind} if kind else r.scope
    return Step("get_attention", args, skip=1, stop=1 + 2 * count)


def _forecast(r: Reading) -> tuple[Step, ...]:
    return (Step("get_delay_prediction", r.scope, stop=3), _actions(r, "task"))


def _finance(r: Reading) -> tuple[Step, ...]:
    return (Step("get_finance", r.scope),)


def _tasks(r: Reading, which: str, kind: AttentionKind) -> tuple[Step, ...]:
    """Cuántas son y, de las más urgentes, qué les pasa y qué hacer con ellas."""
    return (Step("list_tasks", {**r.scope, "filter": which}, stop=1), _actions(r, kind, 3))


def _register(r: Reading, kind: str, about: AttentionKind, **more: Any) -> tuple[Step, ...]:
    listing = Step("list_register", {**r.scope, "kind": kind, **more}, stop=4)
    return (listing, _actions(r, about, 1))


def _behind(kpi: Kpi, r: Reading) -> tuple[Step, ...]:
    """Lo que mueve un KPI. En la cartera, primero, qué proyectos lo mueven."""
    if r.item is None:
        return (_by_project(kpi), *_causes(kpi, r))
    return _causes(kpi, r)


def _by_project(kpi: Kpi) -> Step:
    worst_first = "value_asc" if kpi.direction == "up" else "value_desc"
    spec = {
        "type": "hbar",
        "dataset": "projects",
        "x": {"field": "project"},
        "measures": [{"kpi": kpi.key}],
        "sort": worst_first,
    }
    return Step("create_chart", {"spec": spec, "projects": [ALL]}, stop=1)


def _causes(kpi: Kpi, r: Reading) -> tuple[Step, ...]:
    single = r.item is not None
    match kpi.key:
        case "overdue_ratio":
            return _tasks(r, "overdue", "task")
        case "blocked":
            return _tasks(r, "blocked", "blocked")
        case "milestones_hit":
            return (Step("list_milestones", r.scope, stop=1), _actions(r, "milestone", 3))
        case "unmitigated":
            risks = Step("list_risks", {**r.scope, "without_plan": True}, stop=4)
            return (risks, _actions(r, "risk", 1))
        case "scope_growth":
            return (Step("list_register", {**r.scope, "kind": "CHANGE"}, stop=4),)
        case "plan_growth" if single:
            return (Step("compare_with_baseline", r.scope, stop=4),)
        case "overdue_decisions":
            return _register(r, "DECISION", "decision", only_overdue=True)
        case "delay_probability" | "forecast_slip":
            return _forecast(r) if single else (_actions(r, "task"),)
    match kpi.category:
        case "Plazo":
            return _forecast(r) if single else (_actions(r, "task"),)
        case "Coste":
            return _finance(r) if single else ()
        case "Riesgo":
            return (Step("list_risks", {**r.scope, "only_high": True}, stop=4), _actions(r, "risk"))
        case "Calidad":
            return _register(r, "ISSUE", "issue")
        case "Equipo":
            return (Step("get_team_load", r.scope, stop=4), _actions(r, "person"))
    return (_actions(r),)


# ── KPI ─────────────────────────────────────────────────────────────────────
def about_kpi(r: Reading) -> Plan | None:
    """«¿Por qué está así «Rendimiento de plazo (SPI)» y qué puedo hacer?»."""
    if not r.has(r"por que") or (kpi := kpi_in(r)) is None:
        return None
    value = Step("get_kpis", {**r.scope, "names": [kpi.key]}, stop=1)
    return Plan(
        (value, *_behind(kpi, r)),
        (f"¿Cómo ha evolucionado «{kpi.name}»?", "¿Qué es lo más urgente?"),
    )


# ── Alerta ──────────────────────────────────────────────────────────────────
def about_alert(r: Reading) -> Plan | None:
    """«¿Por qué salta la alerta «Se acumulan bloqueos» en ERP?»."""
    match = re.search(rf"\balerta\s+{QUOTED}", r.raw, re.IGNORECASE)
    if match is None:
        return None
    title = normalize(match[1])
    rule = next((w.id for w in warning_rules() if normalize(w.title) == title), "")
    behind: tuple[Step, ...]
    match rule:
        case "delay_risk" if r.item is not None:
            behind = _forecast(r)
        case "cost_performance":
            behind = _finance(r) if r.item is not None else ()
        case "blocked_tasks":
            behind = _tasks(r, "blocked", "blocked")
        case "overdue_tasks":
            behind = _tasks(r, "overdue", "task")
        case "open_issues":
            behind = _register(r, "ISSUE", "issue")
        case "pending_decisions":
            behind = _register(r, "DECISION", "decision")
        case _:
            behind = (_actions(r, "task", 3),)
    return Plan(
        (Step("list_early_warnings", {**r.scope, "alert": match[1]}, stop=2), *behind),
        ("¿Qué alertas hay abiertas?", "¿Qué ha cambiado esta semana?"),
    )


# ── Objetivo ────────────────────────────────────────────────────────────────
def about_goal(r: Reading) -> Plan | None:
    """«¿Cómo va el objetivo «Cumplir las fechas que prometemos»?»."""
    match = re.search(rf"\bobjetivo\s+{QUOTED}", r.raw, re.IGNORECASE)
    if match is None:
        return None
    return Plan(
        (Step("get_goals", {"project": ALL, "goal": match[1]}),),
        ("¿Cómo van los objetivos?", "¿Qué es lo más urgente?"),
    )


# ── Gráfico ─────────────────────────────────────────────────────────────────
_EXPLAIN = re.compile(
    r"\b(?:expl[ií]ca\w*|interpreta\w*|qu[eé] (?:significa|dice|muestra|ense[ñn]a|cuenta)|"
    r"c[oó]mo se (?:lee|interpreta))\b.*\bgr[aá]fic[oa]\b",
    re.IGNORECASE | re.DOTALL,
)
# De qué habla cada conjunto de datos, para contar algo más que el dibujo.
_KIND_OF: dict[str, AttentionKind] = {
    "tasks": "task",
    "risks": "risk",
    "issues": "issue",
    "decisions": "decision",
    "people": "person",
    "workload": "person",
}
_MONEY = frozenset({"bac", "ac", "ev", "pv", "eac"})
# Y de qué hablan las métricas del histórico que no son de tareas.
_FIELDS: tuple[tuple[str, AttentionKind], ...] = (
    ("issues_", "issue"),
    ("decisions_", "decision"),
    ("risk", "risk"),
)


def about_chart(r: Reading) -> Plan | None:
    """«Explícame el gráfico «Matriz de riesgos»»: qué se ve y qué hay detrás."""
    if r.chart is not None:
        return _explained(r, r.chart.spec, {"library": ASKED_CHART})
    if _EXPLAIN.search(r.raw) is None:
        return None
    if (name := quoted(r.raw)) is not None:
        wanted = normalize(name)
        for item in chart_library().values():
            if normalize(item.name) == wanted:
                return _explained(r, item.spec, {"library": item.key})
        # Uno que se dibujó con otro nombre: se habla de lo que dice su título.
        r = replace(r, raw=name, text=plain(name))
    spec = suggest_chart(r.raw, r.kpis, team(r))
    if spec is not None:
        return _explained(r, spec, {"spec": spec.model_dump(mode="json", exclude_defaults=True)})
    if name is None:
        return None
    return Plan(
        say=f"No sé qué gráfico es «{name}». Ábrelo y pregúntame desde su menú, o dime qué "
        "datos quieres ver.",
        follow_ups=_SOME_CHARTS,
    )


_SOME_CHARTS = (
    "Gráfico de tareas por responsable",
    "Matriz de riesgos",
    "Evolución del avance por proyecto",
)


def _explained(r: Reading, spec: ChartSpec, which: dict[str, Any]) -> Plan:
    projects = [r.project] if r.project else []
    drawing = Step("create_chart", {**which, "projects": projects}, stop=2)
    return Plan((drawing, *_background(r, spec)), ("¿Qué es lo más urgente?", _next(r)))


def _next(r: Reading) -> str:
    return "¿Cómo van los proyectos?" if r.item is None else "¿Cuándo terminará el proyecto?"


def _background(r: Reading, spec: ChartSpec) -> tuple[Step, ...]:
    kpis = [r.kpis[m.kpi] for m in spec.measures if m.kpi in r.kpis]
    if kpis:
        return _causes(kpis[0], r)
    fields = {m.field for m in spec.measures if m.field}
    if spec.dataset == "budget" or fields & _MONEY:
        return _finance(r) if r.item is not None else ()
    if spec.dataset == "milestones":
        return (_actions(r, "milestone"),)
    if spec.dataset == "changes":
        return (Step("list_register", {**r.scope, "kind": "CHANGE"}, stop=4),)
    kind = _KIND_OF.get(spec.dataset) or next(
        (kind for prefix, kind in _FIELDS if any(f.startswith(prefix) for f in fields)), None
    )
    if kind is not None:
        return (_actions(r, kind),)
    return (Step("get_portfolio", stop=3),) if r.item is None else (_actions(r),)


def draw_chart(r: Reading) -> Plan | None:
    """«Gráfico de tareas por responsable»."""
    if not r.has(
        r"graficos?|graficas?|diagramas?|dibuja\w*|visualiza\w*|barras|tarta|mapa de calor|matriz"
    ):
        return None
    spec = suggest_chart(r.raw, r.kpis, team(r))
    if spec is None:
        return Plan(
            say="No he reconocido qué quieres representar. Dime qué datos y cómo repartirlos.",
            follow_ups=_SOME_CHARTS,
        )
    raw: dict[str, Any] = spec.model_dump(mode="json", exclude_defaults=True)
    projects = [r.project] if r.project else []
    # El proyecto del que se habla ya se tiene en cuenta aparte.
    known = [f"{i.project.name} {i.project.code}" for i in r.scoped]
    return Plan(
        (Step("create_chart", {"spec": raw, "projects": projects}, stop=1),),
        ("¿Qué tareas están vencidas?", "¿Cómo ha evolucionado el avance?"),
        skipped=tuple(unread(r.raw, spec, r.kpis, known=known)),
    )


def team(r: Reading) -> Sequence[str]:
    return [p.resource for i in r.scoped for p in i.analysis.data.resources]
