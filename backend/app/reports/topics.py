"""Temas de los que habla un informe.

Cada tema reúne conclusiones de las mismas herramientas que usa el copiloto: ya
vienen redactadas, con su evidencia, y dicen lo mismo en los dos sitios.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app import formatting as fmt
from app.assistant import tools as _catalog  # noqa: F401 - da de alta las herramientas
from app.assistant.toolbox import PORTFOLIO, Finding, Toolbox, call_tool
from app.assistant.tools.goals import find_goals, tell_goals
from app.intelligence.grading import plural
from app.reports.blocks import Scope
from app.schemas.domain import ClaimType

Compose = Callable[[Toolbox, int], Awaitable[Sequence[Finding]]]

_BOTH: tuple[Scope, ...] = ("project", "portfolio")


@dataclass(frozen=True, slots=True)
class Topic:
    key: str
    name: str
    description: str
    scopes: tuple[Scope, ...]
    compose: Compose


def scope_of(box: Toolbox) -> Scope:
    return "project" if box.focus is not None else "portfolio"


async def _ask(box: Toolbox, tool: str, **args: Any) -> list[Finding]:
    return (await call_tool(box, tool, args)).findings


def _tool(name: str, stop: int | None = None, *, uses_days: str = "", **args: Any) -> Compose:
    async def compose(box: Toolbox, days: int) -> Sequence[Finding]:
        extra = {uses_days: days} if uses_days else {}
        return (await _ask(box, name, **args, **extra))[:stop]

    return compose


async def _summary(box: Toolbox, days: int) -> Sequence[Finding]:
    """Cómo va, qué se espera, qué urge y qué ha cambiado, en ese orden."""
    attention = await _ask(box, "get_attention")
    changes = await _ask(box, "get_recent_changes", days=days)
    if box.focus is None:
        status = await _ask(box, "get_portfolio")
        predictions = [f for f in status[1:] if f.claim_type is ClaimType.PREDICTION]
        return [*status[:1], *predictions[:1], *changes[:1], *attention[:3]]
    status = await _ask(box, "get_project_health")
    forecast = await _ask(box, "get_delay_prediction")
    return [*status[:1], *forecast[:2], *attention[1:3], *changes[:1]]


async def _status(box: Toolbox, _days: int) -> Sequence[Finding]:
    return await _ask(box, "get_project_health" if box.focus is not None else "get_portfolio")


async def _forecast(box: Toolbox, _days: int) -> Sequence[Finding]:
    if box.focus is not None:
        return await _ask(box, "get_delay_prediction")
    scoped = await box.load(box.projects)
    known = [(i, i.analysis.forecast) for i in scoped if i.analysis.forecast is not None]
    late = sorted(
        ((i, f) for i, f in known if f.delay_probability >= 50),
        key=lambda pair: -pair[1].delay_probability,
    )
    lead = (
        f"{plural(len(late), 'proyecto tiene', 'proyectos tienen')} más probabilidad de terminar "
        "tarde que a tiempo."
        if late
        else "Ningún proyecto tiene más probabilidad de terminar tarde que a tiempo."
    )
    findings = [box.say(lead, PORTFOLIO, ClaimType.PREDICTION)]
    for item, forecast in late[:8]:
        findings.append(
            box.say(
                f"{item.name}: {fmt.chance(forecast.delay_probability)} de probabilidad de "
                f"terminar después del {fmt.short_date(forecast.committed_end)}. Fecha prudente: "
                f"{fmt.short_date(forecast.p80)}.",
                item.forecast_place(),
                ClaimType.PREDICTION,
            )
        )
    return findings


async def _finance(box: Toolbox, _days: int) -> Sequence[Finding]:
    if box.focus is not None:
        return await _ask(box, "get_finance")
    scoped = await box.load(box.projects)
    rated = [
        (i, evm)
        for i in scoped
        if (evm := i.analysis.evm) is not None
        and evm.unit == "currency"
        and evm.eac is not None
        and evm.eac_variance_pct is not None
    ]
    if not rated:
        return [box.say("Ningún proyecto tiene presupuesto que valorar.", PORTFOLIO)]
    over = [(i, evm) for i, evm in rated if (evm.eac_variance_pct or 0) >= 5]
    over.sort(key=lambda pair: -(pair[1].eac_variance_pct or 0))
    lead = (
        f"De {plural(len(rated), 'proyecto', 'proyectos')} con presupuesto, "
        f"{plural(len(over), 'acabará', 'acabarán')} al menos un 5{fmt.NBSP}% por encima si "
        f"{'sigue' if len(over) == 1 else 'siguen'} a este ritmo."
        if over
        else f"Los {plural(len(rated), 'proyecto', 'proyectos')} con presupuesto van camino de "
        f"acabar a menos de un 5{fmt.NBSP}% de lo previsto."
    )
    findings = [box.say(lead, PORTFOLIO, ClaimType.PREDICTION)]
    for item, evm in over[:6]:
        findings.append(
            box.say(
                f"{item.name}: {fmt.money(evm.eac or 0, item.currency)} al cierre, un "
                f"{fmt.quantity(evm.eac_variance_pct, 'pct')} por encima de los "
                f"{fmt.money(evm.bac, item.currency)} presupuestados.",
                item.at("budget"),
                ClaimType.PREDICTION,
            )
        )
    return findings


async def _goals(box: Toolbox, _days: int) -> Sequence[Finding]:
    return (await tell_goals(box, box.focus, is_shared=True)).findings


async def has_goals(box: Toolbox) -> bool:
    return bool(await find_goals(box, box.focus, is_shared=True))


_TOPICS = (
    Topic("summary", "Resumen", "Cómo va, qué se espera y qué es lo primero.", _BOTH, _summary),
    Topic("status", "Estado y motivos", "Cada dimensión con problemas y por qué.", _BOTH, _status),
    Topic(
        "changes",
        "Novedades",
        "Lo terminado, lo bloqueado y lo que ha vencido en el periodo.",
        _BOTH,
        _tool("get_recent_changes", uses_days="days"),
    ),
    Topic(
        "goals",
        "Objetivos",
        "Cuánto se ha avanzado hacia cada uno y qué lo frena.",
        _BOTH,
        _goals,
    ),
    Topic(
        "attention",
        "Qué necesita atención",
        "Lo más urgente, con el siguiente paso.",
        _BOTH,
        _tool("get_attention"),
    ),
    Topic(
        "upcoming",
        "Lo que vence pronto",
        "Tareas que terminan en las dos semanas siguientes.",
        _BOTH,
        _tool("list_tasks", 9, filter="due_soon", within_days=14),
    ),
    Topic(
        "forecast",
        "Pronóstico de fechas",
        "Probabilidad de retraso, fechas y causas.",
        _BOTH,
        _forecast,
    ),
    Topic(
        "milestones",
        "Hitos",
        "Los pendientes, con su fecha prudente.",
        _BOTH,
        _tool("list_milestones", 9),
    ),
    Topic(
        "finance",
        "Presupuesto",
        "Gasto, valor ganado y coste previsto al cierre.",
        _BOTH,
        _finance,
    ),
    Topic(
        "risks",
        "Riesgos principales",
        "Los más graves, con su mitigación.",
        _BOTH,
        _tool("list_risks", 6),
    ),
    Topic(
        "issues",
        "Incidencias abiertas",
        "De más a menos graves.",
        _BOTH,
        _tool("list_register", 7, kind="ISSUE"),
    ),
    Topic(
        "decisions",
        "Decisiones pendientes",
        "Las que están esperando respuesta.",
        _BOTH,
        _tool("list_register", 7, kind="DECISION"),
    ),
    Topic(
        "change_requests",
        "Cambios de alcance",
        "Los pedidos y su impacto en plazo y coste.",
        _BOTH,
        _tool("list_register", 7, kind="CHANGE"),
    ),
    Topic(
        "warnings",
        "Alertas de tendencia",
        "Indicadores que llevan semanas empeorando.",
        _BOTH,
        _tool("list_early_warnings"),
    ),
    Topic(
        "team",
        "Carga del equipo",
        "Quién supera su disponibilidad y quién va a faltar.",
        _BOTH,
        _tool("get_team_load"),
    ),
)
TOPICS = {topic.key: topic for topic in _TOPICS}
