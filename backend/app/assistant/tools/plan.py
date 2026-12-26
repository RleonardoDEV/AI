"""El plan: tareas, hitos, pronóstico de fechas y simulación de cambios."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Literal

import anyio.to_thread
from pydantic import Field

from app import formatting as fmt
from app.assistant.toolbox import (
    MAX_ROWS,
    PORTFOLIO,
    ProjectArgs,
    ScopeArgs,
    Scoped,
    Toolbox,
    ToolInputError,
    ToolOutput,
    tool,
)
from app.assistant.tools.status import FACT, PREDICTION
from app.intelligence.grading import plural
from app.intelligence.rag.search import normalize
from app.intelligence.whatif.engine import Change, simulate
from app.labels import HEALTH, TASK_STATUS
from app.schemas.domain import TaskRow, TaskStatus

TaskFilter = Literal[
    "all",
    "open",
    "overdue",
    "blocked",
    "due_soon",
    "critical",
    "unassigned",
    "in_progress",
    "done_recently",
]

# (una, varias) para la frase que encabeza el listado.
_NAMES: dict[str, tuple[str, str]] = {
    "all": ("tarea", "tareas"),
    "open": ("tarea abierta", "tareas abiertas"),
    "overdue": ("tarea vencida", "tareas vencidas"),
    "blocked": ("tarea bloqueada", "tareas bloqueadas"),
    "due_soon": ("tarea vence", "tareas vencen"),
    "critical": ("tarea abierta en la ruta crítica", "tareas abiertas en la ruta crítica"),
    "unassigned": ("tarea abierta sin responsable", "tareas abiertas sin responsable"),
    "in_progress": ("tarea en curso", "tareas en curso"),
    "done_recently": ("tarea terminada", "tareas terminadas"),
}


class TasksArgs(ScopeArgs):
    filter: TaskFilter = Field(default="open", description="Qué tareas interesan.")
    owner: str | None = Field(default=None, description="Nombre, o parte, de la persona.")
    phase: str | None = Field(default=None, description="Nombre de la fase.")
    text: str | None = Field(default=None, description="Palabras del título o código de tarea.")
    within_days: int = Field(
        default=14, ge=0, le=180, description="Días que abarcan «due_soon» y «done_recently»."
    )

    @property
    def horizon(self) -> str:
        if self.filter not in ("due_soon", "done_recently"):
            return ""
        if self.within_days == 0:
            return " hoy"
        days = self.within_days
        if self.filter == "due_soon":
            return f" en los próximos {days} días" if days > 1 else " entre hoy y mañana"
        return f" en los últimos {days} días" if days > 1 else " entre ayer y hoy"


def _matches(args: TasksArgs, item: Scoped, today: dt.date) -> Callable[[TaskRow], bool]:
    planned = {t.key: t for t in item.analysis.schedule.tasks}
    span = dt.timedelta(days=args.within_days)
    soon, recent = today + span, today - span

    def check(task: TaskRow) -> bool:
        current = planned.get(task.task_id)
        match args.filter:
            case "open":
                wanted = task.is_open
            case "overdue":
                wanted = task.is_open and task.days_late(today) > 0
            case "blocked":
                wanted = task.status is TaskStatus.BLOCKED
            case "due_soon":
                end = task.planned_end
                wanted = task.is_open and end is not None and today <= end <= soon
            case "critical":
                wanted = task.is_open and current is not None and current.critical
            case "unassigned":
                wanted = task.is_open and not task.owner and not task.milestone
            case "in_progress":
                wanted = task.status is TaskStatus.IN_PROGRESS
            case "done_recently":
                end = task.actual_end
                wanted = task.status is TaskStatus.DONE and end is not None and end >= recent
            case _:
                wanted = True
        if not wanted:
            return False
        if args.owner and normalize(args.owner) not in normalize(task.owner or ""):
            return False
        if args.phase and normalize(args.phase) not in normalize(task.phase or ""):
            return False
        return not args.text or normalize(args.text) in normalize(f"{task.task_id} {task.task}")

    return check


def describe_task(item: Scoped, task: TaskRow, today: dt.date, *, with_owner: bool = True) -> str:
    """«D1 · Integración: vencida hace 12 días, 45 % hecho, la lleva Marcos»."""
    planned = item.analysis.schedule.task(task.task_id)
    parts = []
    if task.status is TaskStatus.DONE:
        when = f" el {fmt.short_date(task.actual_end)}" if task.actual_end else ""
        parts.append(f"terminada{when}")
    elif task.status is TaskStatus.CANCELLED:
        parts.append("cancelada")
    elif task.status is TaskStatus.BLOCKED:
        age = (today - task.blocked_since).days if task.blocked_since else None
        since = f" desde hace {plural(age, 'día', 'días')}" if age else ""
        reason = f" ({task.blocked_reason})" if task.blocked_reason else ""
        parts.append(f"bloqueada{since}{reason}")
    else:
        late = task.days_late(today)
        if late > 0:
            parts.append(f"vencida hace {plural(late, 'día', 'días')}")
        elif task.planned_end:
            parts.append(f"vence el {fmt.short_date(task.planned_end)}")
        if planned is not None and task.status is TaskStatus.IN_PROGRESS:
            parts.append(f"{fmt.quantity(planned.progress_pct, 'pct')} hecho")
        if planned is not None and planned.critical:
            parts.append("en la ruta crítica")
    if task.owner:
        parts += [task.owner] if with_owner else []
    elif task.is_open and not task.milestone:
        parts.append("sin responsable")
    return f"{task.task_id} · {task.task}: {', '.join(parts)}."


@tool(
    "list_tasks",
    "Consultando el plan",
    """Tareas de uno o de todos los proyectos según su situación (vencidas, bloqueadas,
    críticas, sin responsable…), la persona que las lleva, la fase o unas palabras.""",
    TasksArgs,
)
async def list_tasks(box: Toolbox, args: TasksArgs) -> ToolOutput:
    projects = box.some(args.project)
    scoped = await box.load(projects)
    found: list[tuple[Scoped, TaskRow]] = []
    for item in scoped:
        check = _matches(args, item, box.today)
        found += [(item, t) for t in item.analysis.data.tasks if check(t)]
    if args.filter == "done_recently":
        found.sort(key=lambda pair: pair[1].actual_end or dt.date.min, reverse=True)
    else:
        found.sort(key=lambda p: (-p[1].days_late(box.today), p[1].planned_end or dt.date.max))
    one, many = (f"{name}{args.horizon}" for name in _NAMES[args.filter])
    where = box.subject(projects)
    if args.owner:
        full = {t.owner for _, t in found if t.owner}
        where = f"de {next(iter(full)) if len(full) == 1 else args.owner} {where}"
    place = scoped[0].at("project_plan") if len(scoped) == 1 else PORTFOLIO
    if not found:
        text = f"Ninguna {one} {where}." if args.filter == "due_soon" else f"No hay {many} {where}."
        return box.listing(text, place, [])
    rows = []
    for item, task in found[:MAX_ROWS]:
        planned = item.analysis.schedule.task(task.task_id)
        rows.append(
            {
                "project": item.project.code,
                "key": task.task_id,
                "title": task.task,
                "owner": task.owner,
                "phase": task.phase,
                "status": TASK_STATUS[task.status],
                "planned_start": task.planned_start,
                "planned_end": task.planned_end,
                "projected_finish": (planned.finish if planned and not planned.supposed else None),
                "progress_pct": planned.progress_pct if planned else None,
                "days_late": max(0, task.days_late(box.today)),
                "critical": planned.critical if planned else None,
                "blocked_reason": task.blocked_reason,
                "depends_on": task.depends_on,
            }
        )
    verb = "" if args.filter == "due_soon" else "Hay "
    lead = f"{verb}{plural(len(found), one, many)} {where}"
    more = f" Se muestran {MAX_ROWS}." if len(found) > MAX_ROWS else ""
    out = box.listing(f"{lead}.{more}", place, rows)
    for item, task in found[:MAX_ROWS]:
        prefix = f"{item.name} · " if len(scoped) > 1 else ""
        text = prefix + describe_task(item, task, box.today, with_owner=not args.owner)
        out.findings.append(box.say(text, item.at("project_plan", task.task_id)))
    return out


class MilestonesArgs(ScopeArgs):
    pending_only: bool = Field(default=True, description="Solo los que faltan por cumplir.")


@tool(
    "list_milestones",
    "Mirando los hitos",
    """Hitos con su fecha planificada, la que apunta el plan de hoy, la prudente (P80) y la
    probabilidad de que lleguen tarde.""",
    MilestonesArgs,
)
async def list_milestones(box: Toolbox, args: MilestonesArgs) -> ToolOutput:
    projects = box.some(args.project)
    scoped = await box.load(projects)
    rows, lines = [], []
    for item in scoped:
        chances = {
            m.key: m for m in (item.analysis.forecast.milestones if item.analysis.forecast else ())
        }
        for task in item.analysis.schedule.tasks:
            if not task.milestone or (args.pending_only and task.status is TaskStatus.DONE):
                continue
            predicted = chances.get(task.key)
            expected = None if task.supposed else task.finish
            rows.append(
                {
                    "project": item.project.code,
                    "key": task.key,
                    "title": task.title,
                    "status": TASK_STATUS[task.status],
                    "planned": task.planned_end,
                    "projected": expected,
                    "p80": predicted.p80 if predicted else None,
                    "delay_probability_pct": predicted.delay_probability if predicted else None,
                }
            )
            lines.append((task.planned_end or expected or dt.date.max, item, task, predicted))
    names = ("hito pendiente", "hitos pendientes") if args.pending_only else ("hito", "hitos")
    where = box.subject(projects)
    place = scoped[0].at("project_plan") if len(scoped) == 1 else PORTFOLIO
    if not rows:
        return box.listing(f"No hay {names[1]} {where}.", place, [])
    rows.sort(key=lambda r: str(r["planned"] or r["projected"]))
    out = box.listing(f"Hay {plural(len(rows), *names)} {where}.", place, rows[:MAX_ROWS])
    for _, item, task, predicted in sorted(lines, key=lambda line: line[0])[:10]:
        prefix = f"{item.name} · " if len(scoped) > 1 else ""
        planned = f"previsto el {fmt.short_date(task.planned_end)}" if task.planned_end else ""
        if task.status is TaskStatus.DONE:
            when = "" if task.supposed else f" el {fmt.short_date(task.finish)}"
            text, claim = f"{prefix}{task.title}: cumplido{when}.", FACT
        elif predicted is None:
            text, claim = f"{prefix}{task.title}: {planned or 'sin fecha'}.", FACT
        else:
            text = (
                f"{prefix}{task.title}: {planned}. Probabilidad de llegar tarde: "
                f"{fmt.chance(predicted.delay_probability)}. Fecha prudente: "
                f"{fmt.short_date(predicted.p80)}."
            )
            claim = PREDICTION
        at = item.at("project_plan", task.key)
        out.findings.append(
            box.say(text, item.forecast_place() if claim is PREDICTION else at, claim)
        )
    return out


def _shift(days: int) -> str:
    if days == 0:
        return "justo en la fecha comprometida"
    amount = plural(abs(days), "día", "días")
    return f"{amount} {'después' if days > 0 else 'antes'} de lo comprometido"


@tool(
    "get_delay_prediction",
    "Calculando el pronóstico",
    """Probabilidad de que el proyecto termine tarde, fechas probable (P50) y prudente (P80) y
    qué factores pesan más. Sale de una simulación de Monte Carlo sobre el plan.""",
    ProjectArgs,
)
async def get_delay_prediction(box: Toolbox, args: ProjectArgs) -> ToolOutput:
    item = await box.load_one(args.project)
    forecast, schedule = item.analysis.forecast, item.analysis.schedule
    if forecast is None:
        reason = (
            "el plan no tiene tareas"
            if not item.analysis.data.tasks
            else "no queda trabajo pendiente"
            if not item.analysis.network.open_nodes
            else "las tareas pendientes no tienen fechas"
        )
        text = f"No hay pronóstico para {item.name}: {reason}."
        return box.listing(text, item.view("Pronóstico", "forecast"), {})
    place = item.forecast_place()
    data = {
        "delay_probability_pct": forecast.delay_probability,
        "committed_end": forecast.committed_end,
        "p10": forecast.p10,
        "p50": forecast.p50,
        "p80": forecast.p80,
        "p90": forecast.p90,
        "delay_days_p50": forecast.delay_days_p50,
        "delay_days_p80": forecast.delay_days_p80,
        "plan_projected_finish": schedule.projected_finish,
        "factors": [
            {"factor": f.label, "points": f.points, "detail": f.detail} for f in forecast.factors
        ],
        "assumptions": forecast.assumptions,
        "simulations": forecast.iterations,
    }
    out = box.listing(
        f"La probabilidad de que {item.name} termine más tarde del "
        f"{fmt.short_date(forecast.committed_end)}, la fecha comprometida, es "
        f"{fmt.of(fmt.chance(forecast.delay_probability))}.",
        place,
        data,
        PREDICTION,
    )
    out.findings.append(
        box.say(
            f"En la mitad de los casos terminaría antes del {fmt.short_date(forecast.p50)} "
            f"({_shift(forecast.delay_days_p50)}). La fecha prudente, que se cumple en 8 de cada "
            f"10, es el {fmt.short_date(forecast.p80)} ({_shift(forecast.delay_days_p80)}).",
            place,
            PREDICTION,
        )
    )
    weights = sorted((f for f in forecast.factors if f.points >= 1), key=lambda f: -f.points)
    if weights:
        causes = fmt.join(
            [f"{f.label.lower()} (+{fmt.quantity(f.points, 'points')})" for f in weights[:3]]
        )
        out.findings.append(box.say(f"Lo que más pesa: {causes}.", place, PREDICTION))
        out.findings += [box.say(f"{f.label}: {f.detail}.", place) for f in weights[:2] if f.detail]
    upcoming = forecast.next_milestone
    if upcoming is not None:
        out.findings.append(
            box.say(
                f"El próximo hito, «{upcoming.title}», está previsto el "
                f"{fmt.short_date(upcoming.planned)}. Probabilidad de llegar tarde: "
                f"{fmt.chance(upcoming.delay_probability)}.",
                place,
                PREDICTION,
            )
        )
    return out


# Cambios que se prueban a la vez en una simulación.
MAX_CHANGES = 12


class WhatIfArgs(ProjectArgs):
    changes: list[Change] = Field(
        min_length=1,
        max_length=MAX_CHANGES,
        description="Cambios que se prueban a la vez. Las tareas se citan por su código y las "
        "personas por su nombre completo: consúltalos antes si no los conoces.",
    )


def _compare(label: str, before: str, after: str) -> str:
    if before == after:
        return f"{label} no cambia ({after})"
    return f"{label} pasa {fmt.of(before)} {fmt.to(after)}"


@tool(
    "simulate_changes",
    "Simulando el cambio",
    """Qué pasaría con las fechas, el riesgo de retraso, el estado y la carga si cambiara algo:
    una persona menos o más, una tarea que se retrasa o se elimina, un bloqueo que se
    resuelve en una fecha, más o menos trabajo, u otra fecha comprometida. No modifica el
    proyecto.""",
    WhatIfArgs,
)
async def simulate_changes(box: Toolbox, args: WhatIfArgs) -> ToolOutput:
    item = await box.load_one(args.project)
    if not item.analysis.data.tasks:
        raise ToolInputError("El proyecto no tiene tareas: no hay plan que simular.")
    result = await anyio.to_thread.run_sync(
        lambda: simulate(
            item.analysis,
            args.changes,
            seed_name=str(item.project.id),
            calendar=box.settings.calendar(),
            tolerance_workdays=box.settings.tolerance_workdays,
        )
    )
    before, after = result.baseline, result.scenario
    place = item.view("Simulación", "forecast")
    finish = (before.schedule.projected_finish, after.schedule.projected_finish)
    chance = (
        before.forecast.delay_probability if before.forecast else None,
        after.forecast.delay_probability if after.forecast else None,
    )
    prudent = (
        before.forecast.p80 if before.forecast else None,
        after.forecast.p80 if after.forecast else None,
    )
    moved = []
    for task in before.schedule.tasks:
        now = after.schedule.task(task.key)
        if now is None or now.supposed or task.supposed:
            continue
        if now.finish != task.finish:
            days = (now.finish - task.finish).days
            moved.append({"key": task.key, "title": task.title, "days": days})
    moved.sort(key=lambda m: -abs(int(str(m["days"]))))
    data = {
        "changes": result.changes,
        "assumptions": result.assumptions,
        "before": {
            "projected_finish": finish[0],
            "delay_probability_pct": chance[0],
            "p80": prudent[0],
            "health": HEALTH[before.health.overall],
            "team_load_pct": result.baseline_load,
        },
        "after": {
            "projected_finish": finish[1],
            "delay_probability_pct": chance[1],
            "p80": prudent[1],
            "health": HEALTH[after.health.overall],
            "team_load_pct": result.scenario_load,
        },
        "moved_tasks": moved[:10],
    }
    if finish[0] is None or finish[1] is None:
        lead = "El cambio no deja un plan con fecha de fin."
    else:
        days = (finish[1] - finish[0]).days
        moves = (
            "no se mueve"
            if days == 0
            else f"se {'retrasa' if days > 0 else 'adelanta'} {plural(abs(days), 'día', 'días')}"
        )
        lead = (
            f"El fin previsto de {item.name} {moves}: "
            f"{'sigue en' if days == 0 else 'pasa al'} {'el ' if days == 0 else ''}"
            f"{fmt.short_date(finish[1])}."
        )
    out = box.listing(lead, place, data, PREDICTION)
    out.findings.append(box.say(f"Se ha simulado: {fmt.join(list(result.changes))}.", place))
    if chance[0] is not None and chance[1] is not None:
        text = _compare(
            "La probabilidad de retraso",
            fmt.chance(chance[0]),
            fmt.chance(chance[1]),
        )
        out.findings.append(box.say(f"{text}.", place, PREDICTION))
    if prudent[0] is not None and prudent[1] is not None:
        text = _compare("La fecha prudente", fmt.short_date(prudent[0]), fmt.short_date(prudent[1]))
        out.findings.append(box.say(f"{text}.", place, PREDICTION))
    if before.health.overall is not after.health.overall:
        text = _compare("El estado", HEALTH[before.health.overall], HEALTH[after.health.overall])
        out.findings.append(box.say(f"{text}.", place, PREDICTION))
    if result.baseline_load is not None and result.scenario_load is not None:
        text = _compare(
            "La carga del equipo",
            fmt.quantity(round(result.baseline_load), "pct"),
            fmt.quantity(round(result.scenario_load), "pct"),
        )
        out.findings.append(box.say(f"{text}.", place, PREDICTION))
    if moved:
        names = fmt.join(
            [f"«{m['title']}» ({fmt.signed(float(str(m['days'])), 'days')})" for m in moved[:3]]
        )
        out.findings.append(box.say(f"Lo que más se mueve: {names}.", place, PREDICTION))
    if result.assumptions:
        first = result.assumptions[0]
        out.findings.append(box.say(f"Se supone que {first[:1].lower()}{first[1:]}", place))
    return out
