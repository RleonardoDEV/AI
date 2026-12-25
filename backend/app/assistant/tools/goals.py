"""Objetivos: cómo van y qué los frena."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app import formatting as fmt
from app.assistant.toolbox import (
    ALL,
    MAX_ROWS,
    Finding,
    Place,
    ScopeArgs,
    Toolbox,
    ToolInputError,
    ToolOutput,
    tool,
)
from app.assistant.tools.status import FACT, INFERENCE, PREDICTION
from app.intelligence.goals import GoalState, Measured, describe_missing, describe_result
from app.intelligence.grading import plural
from app.intelligence.kpi.formula import evaluate
from app.intelligence.rag.search import normalize
from app.models import Project
from app.schemas.domain import ClaimType, HealthStatus
from app.services.goals import GoalView, list_goals
from app.services.kpis import workspace_kpis

# Los que se cuentan uno a uno. El total se dice siempre.
_MAX_TOLD = 6


def _place(view: GoalView) -> Place:
    return Place(f"Objetivos · {view.goal.name}", f"/goals/{view.goal.id}", kind="engine")


def _claim(view: GoalView) -> ClaimType:
    # Un avance que sale en parte del pronóstico tampoco es un hecho.
    return PREDICTION if any(r.claim is PREDICTION for r in view.standing.results) else FACT


def _lead(views: list[GoalView], where: str) -> str:
    active = [v for v in views if v.standing.state in (GoalState.ACTIVE, GoalState.ENDED)]
    waiting = len(views) - len(active)
    if not active:
        soon = plural(waiting, "objetivo, que todavía no ha", "objetivos, que todavía no han")
        return f"Hay {soon} empezado{where}."
    late = sum(v.standing.status.rank > HealthStatus.GREEN.rank for v in active)
    fine = sum(v.standing.status is HealthStatus.GREEN for v in active)
    unknown = len(active) - late - fine
    parts = [
        f"{number} {text}"
        for number, text in (
            (fine, "va a tiempo" if fine == 1 else "van a tiempo"),
            (late, "va por detrás" if late == 1 else "van por detrás"),
            (unknown, "sin datos suficientes"),
        )
        if number
    ]
    return (
        f"Hay {plural(len(active), 'objetivo', 'objetivos')} en marcha{where}: {fmt.join(parts)}."
    )


class GoalsArgs(ScopeArgs):
    goal: str | None = Field(
        default=None,
        max_length=200,
        description="Nombre, o parte, de un objetivo: cuenta solo ese, con todos sus resultados.",
    )


@tool(
    "get_goals",
    "Mirando los objetivos",
    """Objetivos del equipo (OKR) con sus resultados clave: cuánto se ha avanzado, si van a
    tiempo según el plazo que ha pasado y qué los frena. Los valores salen de los KPIs. Úsala
    para «¿cómo van los objetivos?» o «¿llegaremos a los OKR del trimestre?».""",
    GoalsArgs,
)
async def get_goals(box: Toolbox, args: GoalsArgs) -> ToolOutput:
    wants_all = args.project == ALL or (not args.project and box.focus is None)
    project = None if wants_all else box.one(args.project)
    if args.goal is None:
        return await tell_goals(box, project)
    async with box.context.db.sessions() as db:
        views = await list_goals(
            box.context,
            db,
            box.principal,
            project_id=project.id if project else None,
            include_closed=True,
        )
    wanted = normalize(args.goal)
    exact = [v for v in views if normalize(v.goal.name) == wanted]
    found = next(iter(exact or [v for v in views if wanted in normalize(v.goal.name)]), None)
    if found is None:
        known = ", ".join(f"«{v.goal.name}»" for v in views[:8]) or "ninguno"
        raise ToolInputError(f"No existe el objetivo «{args.goal}». Hay: {known}.")
    return await _tell_one(box, found)


def _row(view: GoalView) -> dict[str, Any]:
    standing = view.standing
    return {
        "name": view.goal.name,
        "state": standing.state.value,
        "status": standing.status.value,
        "progress_pct": standing.progress and round(standing.progress, 1),
        "expected_pct": round(standing.expected, 1),
        "ends_on": view.goal.ends_on,
        "projects": [p.code for p in view.projects],
        "results": [
            {
                "name": r.result.name,
                "value": fmt.quantity(r.value, r.result.unit, view.currency),
                "start": fmt.quantity(r.result.start, r.result.unit, view.currency),
                "target": fmt.quantity(r.result.target, r.result.unit, view.currency),
                "status": r.status.value,
            }
            for r in standing.results
        ],
    }


async def _tell_one(box: Toolbox, view: GoalView) -> ToolOutput:
    """Un objetivo con todos sus resultados: lo conseguido, lo que falta y qué lo frena."""
    standing, place = view.standing, _place(view)
    out = box.listing(
        f"«{view.goal.name}»: {_begin(view.summary)}", place, _row(view), _claim(view)
    )
    # Lo que va peor, primero.
    results = sorted(standing.results, key=lambda r: (-r.status.rank, -r.gap))
    out.findings += [
        box.say(f"{describe_result(r, view.currency)}.", place, r.claim) for r in results
    ]
    if standing.state is not GoalState.ACTIVE:
        return out
    missing = [(r, text) for r in results if (text := describe_missing(r, view.currency))]
    if missing:
        steps = fmt.join([text for _, text in missing[:4]])
        out.findings.append(box.say(f"Para cumplirlo hay que {steps}.", place, INFERENCE))
        out.findings += await _by_project(box, view, missing[0][0])
    return out


async def _by_project(box: Toolbox, view: GoalView, late: Measured) -> list[Finding]:
    """De qué proyectos viene lo que más frena el objetivo."""
    if late.result.kpi is None or len(view.projects) < 2:
        return []
    async with box.context.db.sessions() as db:
        kpi = (await workspace_kpis(db, box.principal.tenant.id)).get(late.result.kpi)
    if kpi is None:
        return []
    sign = 1 if late.direction == "up" else -1
    values = [
        (sign * value, value, item)
        for item in await box.load(view.projects)
        if (value := evaluate(kpi.formula, item.analysis.metrics)) is not None
        and sign * value < sign * late.result.target
    ]
    if not values:
        return []
    values.sort(key=lambda v: (v[0], v[2].name))
    names = fmt.join(
        [f"{i.name} ({fmt.quantity(v, kpi.unit, i.currency)})" for _, v, i in values[:3]]
    )
    text = f"Los proyectos más lejos del objetivo en «{late.result.name}»: {names}."
    return [box.say(text, Place(f"Cartera · {kpi.name}", "/kpis", kind="engine"), late.claim)]


def _begin(text: str) -> str:
    return f"{text[:1].lower()}{text[1:]}"


async def find_goals(
    box: Toolbox, project: Project | None, *, is_shared: bool = False
) -> list[GoalView]:
    """Objetivos abiertos. `is_shared`: lo leerá quien solo ve los proyectos de `box`.

    Un objetivo que además cuenta con otro proyecto le contaría algo de él.
    """
    async with box.context.db.sessions() as db:
        views = await list_goals(
            box.context, db, box.principal, project_id=project.id if project else None
        )
    if not is_shared:
        return views
    known = {p.id for p in box.projects}
    return [v for v in views if {p.id for p in v.projects} <= known]


async def tell_goals(
    box: Toolbox, project: Project | None, *, is_shared: bool = False
) -> ToolOutput:
    views = await find_goals(box, project, is_shared=is_shared)
    where = f" en {project.name}" if project else ""
    home = Place("Objetivos", "/goals", kind="engine")
    if not views:
        return ToolOutput([box.say(f"No hay objetivos en marcha{where}.", home)])
    output = box.listing(_lead(views, where), home, [_row(v) for v in views[:MAX_ROWS]])
    for view in views[:_MAX_TOLD]:
        text = f"«{view.goal.name}»: {_begin(view.summary)}"
        output.findings.append(box.say(text, _place(view), _claim(view)))
        late = view.standing.holding_back
        if late is not None:
            detail = f"{describe_result(late, view.currency)}."
            output.findings.append(box.say(detail, _place(view), late.claim))
    return output
