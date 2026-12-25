"""El plan en el tiempo: qué ha cambiado desde la línea base y cómo reajustarlo."""

from __future__ import annotations

from pydantic import Field

from app import formatting as fmt
from app.assistant.proposals import Proposal, Replan, TakeBaseline
from app.assistant.toolbox import (
    MAX_ROWS,
    ProjectArgs,
    Scoped,
    Toolbox,
    ToolInputError,
    ToolOutput,
    tool,
)
from app.assistant.tools.status import PREDICTION, RECOMMENDATION
from app.authz.projects import can_edit
from app.intelligence.grading import plural
from app.intelligence.rag.search import normalize
from app.intelligence.schedule.compare import ChangeKind, moved_text, photograph, summarize
from app.intelligence.schedule.replan import ReplanOptions
from app.models import Baseline
from app.services.baselines import MAX_BASELINES, compare_with, list_baselines
from app.services.replanning import Outlook, ReplanPreview, preview_replan


class BaselineArgs(ProjectArgs):
    baseline: str | None = Field(
        default=None,
        max_length=120,
        description="Nombre, o parte, de la línea base. Vacío = la de referencia.",
    )


async def _choose(box: Toolbox, item: Scoped, wanted: str | None) -> Baseline:
    async with box.context.db.sessions() as db:
        saved = await list_baselines(db, item.project)
    if not saved:
        raise ToolInputError(
            f"{item.name} no tiene ninguna línea base guardada: no hay con qué comparar el plan."
        )
    if wanted:
        match = next((b for b in saved if normalize(wanted) in normalize(b.name)), None)
        if match is None:
            names = ", ".join(f"«{b.name}»" for b in saved[:10])
            raise ToolInputError(f"No existe la línea base «{wanted}». Hay: {names}.")
        return match
    # Sin referencia, la más antigua es la que más cuenta sobre lo que ha cambiado.
    return next((b for b in saved if b.is_reference), saved[-1])


@tool(
    "compare_with_baseline",
    "Comparando con la línea base",
    """Qué ha cambiado en el plan de un proyecto desde que se guardó una línea base: fecha de fin,
    tareas nuevas, retiradas o movidas, horas y presupuesto. Úsala cuando pregunten por el plan
    inicial, por el crecimiento del alcance o por cuánto se han movido las fechas.""",
    BaselineArgs,
)
async def compare_with_baseline(box: Toolbox, args: BaselineArgs) -> ToolOutput:
    item = await box.load_one(args.project)
    baseline = await _choose(box, item, args.baseline)
    result = compare_with(baseline, item.project, item.analysis, box.settings.calendar())
    texts = summarize(result, item.currency)
    place = item.view(f"Línea base «{baseline.name}»", "plan")
    data = {
        "baseline": baseline.name,
        "taken_on": baseline.taken_on,
        "summary": texts,
        "end_before": result.before.end,
        "end_after": result.after.end,
        "projected_end": result.projected_end,
        "hours_before": result.before.hours,
        "hours_after": result.after.hours,
        "changes": [
            {
                "key": c.key,
                "title": c.title,
                "changes": [str(k) for k in c.kinds],
                "planned_end_before": c.before.end if c.before else None,
                "planned_end_after": c.after.end if c.after else None,
                "workdays_moved": c.days,
                "hours_before": c.before.hours if c.before else None,
                "hours_after": c.after.hours if c.after else None,
            }
            for c in result.changes[:MAX_ROWS]
        ],
        "unchanged": result.unchanged,
    }
    when = f"Desde «{baseline.name}», del {fmt.short_date(baseline.taken_on)}: "
    out = box.listing(f"{when}{texts[0][:1].lower()}{texts[0][1:]}", place, data)
    out.findings += [box.say(text, place) for text in texts[1:]]
    added = [c for c in result.changes if ChangeKind.ADDED in c.kinds]
    if added:
        names = fmt.join([f"«{c.title}»" for c in added[:4]])
        out.findings.append(box.say(f"Lo que se ha añadido: {names}.", place))
    moved = sorted((c for c in result.changes if c.days), key=lambda c: -abs(c.days or 0))
    if moved:
        names = fmt.join([f"«{c.title}» ({moved_text(c.days or 0)})" for c in moved[:3]])
        out.findings.append(box.say(f"Las fechas que más se han movido: {names}.", place))
    return out


class NewBaselineArgs(ProjectArgs):
    name: str | None = Field(
        default=None, min_length=1, max_length=120, description="Vacío = «Plan del» y la fecha."
    )
    is_reference: bool | None = Field(
        default=None,
        description="Si el plan se comparará con esta. Vacío = solo si es la primera.",
    )


@tool(
    "propose_baseline",
    "Preparando una línea base",
    """Prepara una línea base para que quien pregunta la confirme: guarda el plan de hoy, con sus
    fechas, horas y presupuesto, para poder compararlo más adelante. Úsala si piden guardar, fijar
    o congelar el plan. Para ver qué ha cambiado, usa compare_with_baseline.""",
    NewBaselineArgs,
)
async def propose_baseline(box: Toolbox, args: NewBaselineArgs) -> ToolOutput:
    item = await box.load_one(args.project)
    data = item.analysis.data
    async with box.context.db.sessions() as db:
        is_editable = item.project.archived_at is None and await can_edit(
            db, box.principal, item.project.id
        )
        saved = await list_baselines(db, item.project)
    if not is_editable:
        raise ToolInputError(
            f"Quien pregunta solo tiene permiso de lectura en {item.name}: no se puede guardar "
            "ninguna línea base."
        )
    if not data.tasks:
        raise ToolInputError(f"{item.name} todavía no tiene tareas: no hay plan que guardar.")
    if sum(not b.is_automatic for b in saved) >= MAX_BASELINES:
        raise ToolInputError(
            f"{item.name} ya tiene {MAX_BASELINES} líneas base, que es el máximo. Borra alguna "
            "en el plan."
        )
    # Es un nombre que se podrá buscar y corregir: con espacios de los que se teclean.
    name = args.name or f"Plan del {fmt.day_month(box.today)}".replace(fmt.NBSP, " ")
    photo = photograph(data.tasks, data.budget, item.project.target_end)
    # Igual que al guardarla: la primera es la referencia si no se dice otra cosa.
    is_reference = args.is_reference
    if is_reference is None:
        is_reference = not any(b.is_reference for b in saved)
    details = [
        ("Fin planificado", _date(photo.end)),
        ("Contenido", plural(len(photo.tasks), "tarea o hito", "tareas e hitos")),
        ("Trabajo estimado", fmt.quantity(photo.hours, "hours")),
        ("Es la de referencia", "Sí" if is_reference else "No"),
    ]
    title = f"Guardar la línea base «{name}»"
    box.proposals.append(
        Proposal(
            id=f"p{len(box.proposals) + 1}",
            project_id=item.project.id,
            project=item.name,
            title=title,
            details=details,
            item=TakeBaseline(name=name, is_reference=args.is_reference),
        )
    )
    text = (
        f"{title} de {item.name}, con el plan tal como está hoy. Confírmalo para guardarla: "
        "después podrás ver qué ha cambiado desde entonces."
    )
    return ToolOutput(
        [box.say(text, item.view("Líneas base", "plan"), RECOMMENDATION, value=details)]
    )


class ReplanArgs(ProjectArgs):
    pull_forward: bool = Field(
        default=False,
        description="Adelanta también lo que no espera a nadie. Sin esto solo se retrasa lo "
        "necesario.",
    )


def _date(day: object) -> str:
    return fmt.short_date(day) if day else "sin fecha"  # type: ignore[arg-type]


def _pass(before: str, after: str) -> str:
    return after if before == after else f"{before} → {after}"


def _details(preview: ReplanPreview) -> list[tuple[str, str]]:
    before, after = preview.before, preview.after
    rows = [
        ("Tareas que se mueven", str(len(preview.result.moves))),
        ("Fin planificado", _pass(_date(before.planned_end), _date(after.planned_end))),
        (
            "Semanas con sobrecarga",
            _pass(str(before.overloaded_weeks), str(after.overloaded_weeks)),
        ),
    ]
    if before.delay_probability is not None and after.delay_probability is not None:
        rows.append(
            (
                "Probabilidad de retraso",
                _pass(fmt.chance(before.delay_probability), fmt.chance(after.delay_probability)),
            )
        )
    return rows


def _outlook(plan: Outlook) -> dict[str, object]:
    return {
        "planned_end": plan.planned_end,
        "projected_end": plan.projected_end,
        "delay_probability_pct": plan.delay_probability,
        "p80": plan.p80,
        "overloaded_person_weeks": plan.overloaded_weeks,
    }


@tool(
    "propose_replan",
    "Reajustando el plan",
    """Calcula fechas que se pueden cumplir para el trabajo pendiente de un proyecto, con sus
    dependencias, bloqueos, ausencias y la capacidad de cada persona, y lo deja preparado para que
    quien pregunta lo confirme. No cambia responsables ni recorta trabajo. Úsala si piden
    replanificar, reajustar, nivelar la carga o un plan realista.""",
    ReplanArgs,
)
async def propose_replan(box: Toolbox, args: ReplanArgs) -> ToolOutput:
    item = await box.load_one(args.project)
    options = ReplanOptions(pull_forward=args.pull_forward)
    preview = await preview_replan(item.project, item.analysis, box.settings, options)
    moves, place = preview.result.moves, item.view("Reajuste del plan", "plan")
    data = {
        "moves": [
            {
                "key": m.key,
                "title": m.title,
                "owner": m.owner,
                "end_before": m.before[1],
                "end_after": m.after[1],
                "workdays": m.days,
                "why": m.detail,
            }
            for m in moves[:MAX_ROWS]
        ],
        "unchanged": preview.result.kept,
        "before": _outlook(preview.before),
        "after": _outlook(preview.after),
        "notes": preview.notes,
        "warnings": preview.result.warnings,
        "assumptions": preview.result.assumptions,
    }
    if not moves:
        text = f"El plan de {item.name} ya cabe en sus fechas: no hay nada que mover."
        return box.listing(text, place, data)
    lead = (
        f"Para que el plan de {item.name} se pueda cumplir hay que mover "
        f"{plural(len(moves), 'tarea', 'tareas')}: el fin planificado "
    )
    before, after = preview.before, preview.after
    lead += (
        f"sigue en el {_date(after.planned_end)}."
        if before.planned_end == after.planned_end
        else f"pasa del {_date(before.planned_end)} al {_date(after.planned_end)}."
    )
    out = box.listing(lead, place, data, PREDICTION)
    if before.overloaded_weeks != after.overloaded_weeks:
        out.findings.append(
            box.say(
                "Las semanas en que alguien trabaja por encima de su capacidad pasan de "
                f"{before.overloaded_weeks} a {after.overloaded_weeks}.",
                place,
                PREDICTION,
            )
        )
    biggest = sorted(moves, key=lambda m: -abs(m.days or 0))[:3]
    for move in biggest:
        shift = f", {moved_text(move.days)}" if move.days else ""
        text = f"«{move.title}» acabaría el {_date(move.after[1])}{shift}. {move.detail}"
        out.findings.append(box.say(text, item.at("project_plan", move.key), PREDICTION))
    out.findings += [box.say(note, place, PREDICTION) for note in preview.notes]
    out.findings += [box.say(w, place) for w in preview.result.warnings[:2]]
    async with box.context.db.sessions() as db:
        is_editable = await can_edit(db, box.principal, item.project.id)
    if item.project.archived_at is None and is_editable:
        details = _details(preview)
        box.proposals.append(
            Proposal(
                id=f"p{len(box.proposals) + 1}",
                project_id=item.project.id,
                project=item.name,
                title=f"Reajustar el plan de {item.name}",
                details=details,
                item=Replan(
                    revision=item.project.revision,
                    as_of=box.today,
                    pull_forward=args.pull_forward,
                ),
            )
        )
        out.findings.append(
            box.say(
                "Si lo confirmas se guardan las fechas nuevas y, antes, una línea base para poder "
                "volver atrás. En el plan puedes ver cada movimiento.",
                place,
                RECOMMENDATION,
                value=details,
            )
        )
    return out
