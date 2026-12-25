"""Objetivos: cómo van y qué los frena."""

from __future__ import annotations

from app import formatting as fmt
from app.assistant.toolbox import ALL, MAX_ROWS, Place, ScopeArgs, Toolbox, ToolOutput, tool
from app.assistant.tools.status import FACT, PREDICTION, join
from app.intelligence.goals import GoalState, describe_result
from app.intelligence.grading import plural
from app.models import Project
from app.schemas.domain import ClaimType, HealthStatus
from app.services.goals import GoalView, list_goals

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
    return f"Hay {plural(len(active), 'objetivo', 'objetivos')} en marcha{where}: {join(parts)}."


@tool(
    "get_goals",
    "Mirando los objetivos",
    """Objetivos del equipo (OKR) con sus resultados clave: cuánto se ha avanzado, si van a
    tiempo según el plazo que ha pasado y qué los frena. Los valores salen de los KPIs. Úsala
    para «¿cómo van los objetivos?» o «¿llegaremos a los OKR del trimestre?».""",
    ScopeArgs,
)
async def get_goals(box: Toolbox, args: ScopeArgs) -> ToolOutput:
    wants_all = args.project == ALL or (not args.project and box.focus is None)
    return await tell_goals(box, None if wants_all else box.one(args.project))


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
    data = [
        {
            "name": v.goal.name,
            "state": v.standing.state.value,
            "status": v.standing.status.value,
            "progress_pct": v.standing.progress and round(v.standing.progress, 1),
            "expected_pct": round(v.standing.expected, 1),
            "ends_on": v.goal.ends_on,
            "projects": [p.code for p in v.projects],
            "results": [
                {
                    "name": r.result.name,
                    "value": fmt.quantity(r.value, r.result.unit, v.currency),
                    "start": fmt.quantity(r.result.start, r.result.unit, v.currency),
                    "target": fmt.quantity(r.result.target, r.result.unit, v.currency),
                    "status": r.status.value,
                }
                for r in v.standing.results
            ],
        }
        for v in views[:MAX_ROWS]
    ]
    output = box.listing(_lead(views, where), home, data)
    for view in views[:_MAX_TOLD]:
        text = f"«{view.goal.name}»: {view.summary[:1].lower()}{view.summary[1:]}"
        output.findings.append(box.say(text, _place(view), _claim(view)))
        late = view.standing.holding_back
        if late is not None:
            detail = f"{describe_result(late, view.currency)}."
            output.findings.append(box.say(detail, _place(view), late.claim))
    return output
