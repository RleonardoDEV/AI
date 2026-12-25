"""Reajuste del plan: se calcula, se compara con el actual y solo entonces se aplica."""

from __future__ import annotations

import dataclasses
import datetime as dt
from dataclasses import dataclass

import anyio.to_thread
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.context import AppContext
from app.errors import ConflictError, InvalidError
from app.intelligence.analysis import ProjectAnalysis, analyze
from app.intelligence.grading import plural
from app.intelligence.schedule.replan import Replan, ReplanOptions, replan
from app.intelligence.schedule.workload import compute_workload
from app.models import Baseline, Project, Task
from app.services.baselines import automatic_name, take_baseline
from app.services.inbox import announce_moves
from app.services.mutations import apply_task_changes, commit_change
from app.services.workspace import WorkspaceSettings

# Semanas en las que se busca sobrecarga: medio año.
_WEEKS = 26


@dataclass(frozen=True, slots=True)
class Outlook:
    """Lo que promete un plan, para poder comparar dos."""

    planned_end: dt.date | None
    projected_end: dt.date | None
    committed_end: dt.date | None
    delay_probability: float | None
    p80: dt.date | None
    # Semanas-persona por encima de la capacidad en el próximo medio año.
    overloaded_weeks: int


@dataclass(frozen=True, slots=True)
class ReplanPreview:
    result: Replan
    before: Outlook
    after: Outlook
    notes: tuple[str, ...]


def _outlook(analysis: ProjectAnalysis, settings: WorkspaceSettings) -> Outlook:
    schedule, forecast = analysis.schedule, analysis.forecast
    load = compute_workload(
        analysis.data, analysis.network, schedule, calendar=settings.calendar(), weeks=_WEEKS
    )
    open_ends = [t.planned_end for t in analysis.data.tasks if t.planned_end]
    return Outlook(
        planned_end=max(open_ends, default=None),
        projected_end=schedule.projected_finish,
        committed_end=schedule.committed_finish,
        delay_probability=forecast.delay_probability if forecast else None,
        p80=forecast.p80 if forecast else None,
        overloaded_weeks=sum(p.overloaded_weeks for p in load),
    )


def _notes(before: Outlook, after: Outlook) -> tuple[str, ...]:
    notes = []
    relief = before.overloaded_weeks - after.overloaded_weeks
    if (
        relief > 0
        and before.projected_end
        and after.projected_end
        and after.projected_end > before.projected_end
    ):
        notes.append(
            "El plan de hoy acabaría antes sobre el papel, pero cuenta con "
            f"{plural(before.overloaded_weeks, 'semana', 'semanas')} de trabajo por encima de la "
            "capacidad de alguien."
        )
    if after.projected_end and after.committed_end and after.projected_end > after.committed_end:
        late = (after.projected_end - after.committed_end).days
        notes.append(
            f"Aun reajustado, acaba {plural(late, 'día', 'días')} después de la fecha "
            "comprometida: hace falta más gente, menos alcance u otra fecha."
        )
    return tuple(notes)


def _compute(
    analysis: ProjectAnalysis, settings: WorkspaceSettings, options: ReplanOptions, seed: str
) -> ReplanPreview:
    data = analysis.data
    result = replan(analysis.network, data.resources, options)
    after = analyze(
        dataclasses.replace(
            data,
            tasks=result.applied_to(data.tasks),
            # La fecha comprometida no se mueve con el plan.
            committed_end=analysis.schedule.committed_finish,
        ),
        seed_name=seed,
        calendar=settings.calendar(),
        tolerance_workdays=settings.tolerance_workdays,
    )
    outlooks = _outlook(analysis, settings), _outlook(after, settings)
    return ReplanPreview(result, *outlooks, notes=_notes(*outlooks))


async def preview_replan(
    project: Project,
    analysis: ProjectAnalysis,
    settings: WorkspaceSettings,
    options: ReplanOptions,
) -> ReplanPreview:
    """Fechas propuestas y qué cambia con ellas. No modifica nada."""
    if not analysis.network.open_nodes:
        raise InvalidError("No queda trabajo pendiente: no hay nada que reajustar.")
    unknown = options.keep - {t.task_id for t in analysis.data.tasks}
    if unknown:
        raise InvalidError(f"No existe ninguna tarea «{min(unknown)}» en este proyecto.")
    return await anyio.to_thread.run_sync(
        _compute, analysis, settings, options, str(project.id), abandon_on_cancel=True
    )


async def apply_replan(
    context: AppContext,
    db: AsyncSession,
    principal: Principal,
    project: Project,
    analysis: ProjectAnalysis,
    options: ReplanOptions,
) -> tuple[Replan, Baseline]:
    """Guarda las fechas nuevas y, antes, una foto del plan para poder volver."""
    settings = WorkspaceSettings.of(principal.tenant)
    result = (await preview_replan(project, analysis, settings, options)).result
    if not result.moves:
        raise ConflictError("El plan ya cabe en sus fechas: no hay nada que mover.")
    today = analysis.data.as_of
    saved = await take_baseline(
        db,
        principal,
        project,
        analysis.data,
        automatic_name("Antes del reajuste", today),
        is_automatic=True,
    )
    tasks = {t.key: t for t in await db.scalars(select(Task).where(Task.project_id == project.id))}
    for move in result.moves:
        task = tasks[move.key]
        start, end = move.after
        apply_task_changes(task, {"planned_start": start, "planned_end": end}, today)
        task.effort_days = move.effort_days
    await announce_moves(
        db, principal, project, [(m.owner, m.title) for m in result.moves if m.owner]
    )
    await commit_change(context, db, principal, project, "plan.replanned", moved=len(result.moves))
    return result, saved
