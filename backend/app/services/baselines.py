"""Líneas base: fotos del plan con las que se compara y a las que se puede volver."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.errors import ConflictError, InvalidError, NotFoundError
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.health.engine import PlanReference, ProjectData
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.compare import (
    PlanComparison,
    PlanPhoto,
    compare_plans,
    photograph,
)
from app.models import Baseline, Project, Task
from app.services.inbox import announce_moves
from app.services.mutations import apply_task_changes

MAX_BASELINES = 30
# De las que guarda el sistema solo se conservan las últimas.
_KEPT_AUTOMATIC = 10


def photo_of(baseline: Baseline) -> PlanPhoto:
    return PlanPhoto.model_validate(baseline.data)


def compare_with(
    baseline: Baseline, project: Project, analysis: ProjectAnalysis, calendar: WorkCalendar
) -> PlanComparison:
    """Lo que ha cambiado entre la foto y el plan de hoy."""
    data = analysis.data
    now = photograph(data.tasks, data.budget, project.target_end)
    return compare_plans(photo_of(baseline), now, analysis.schedule, calendar)


async def reference_plans(
    db: AsyncSession, project_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, PlanReference]:
    """La línea base de referencia de cada proyecto que la tenga."""
    rows = await db.scalars(
        select(Baseline).where(Baseline.project_id.in_(project_ids), Baseline.is_reference)
    )
    return {b.project_id: photo_of(b).as_reference(b.name, b.taken_on) for b in rows}


async def list_baselines(db: AsyncSession, project: Project) -> Sequence[Baseline]:
    rows = await db.scalars(
        select(Baseline)
        .where(Baseline.project_id == project.id)
        .order_by(Baseline.taken_on.desc(), Baseline.created_at.desc())
    )
    return rows.all()


async def require_baseline(db: AsyncSession, project: Project, baseline_id: uuid.UUID) -> Baseline:
    found = await db.scalar(
        select(Baseline).where(Baseline.id == baseline_id, Baseline.project_id == project.id)
    )
    if found is None:
        raise NotFoundError("La línea base no existe.")
    return found


async def _reference(db: AsyncSession, project: Project) -> Baseline | None:
    found: Baseline | None = await db.scalar(
        select(Baseline).where(Baseline.project_id == project.id, Baseline.is_reference)
    )
    return found


async def set_reference(
    db: AsyncSession, project: Project, baseline: Baseline, *, is_reference: bool
) -> None:
    """Contra la referencia se mide si el proyecto va al día. Como mucho hay una."""
    if baseline.is_reference == is_reference:
        return
    if is_reference and (current := await _reference(db, project)):
        current.is_reference = False
        # La base no admite dos a la vez, ni durante un instante.
        await db.flush()
    baseline.is_reference = is_reference


async def take_baseline(
    db: AsyncSession,
    principal: Principal,
    project: Project,
    data: ProjectData,
    name: str,
    *,
    is_automatic: bool = False,
    is_reference: bool | None = None,
) -> Baseline:
    """Guarda el plan de hoy. No confirma la transacción.

    La primera pasa a ser la referencia si no se dice otra cosa, también si la guarda el
    sistema: medir contra unas fechas recién movidas haría parecer que todo va al día.
    """
    if not data.tasks:
        raise InvalidError("El proyecto no tiene tareas: no hay plan que guardar.")
    if not is_automatic:
        saved = await db.scalar(
            select(func.count()).where(
                Baseline.project_id == project.id, Baseline.is_automatic.is_(False)
            )
        )
        if (saved or 0) >= MAX_BASELINES:
            raise ConflictError(
                f"El proyecto ya tiene {MAX_BASELINES} líneas base. Borra alguna para guardar otra."
            )
    if is_reference is None:
        is_reference = await _reference(db, project) is None
    baseline = Baseline(
        tenant_id=project.tenant_id,
        project_id=project.id,
        name=name,
        taken_on=data.as_of,
        is_automatic=is_automatic,
        is_reference=False,
        data=photograph(data.tasks, data.budget, project.target_end).model_dump(mode="json"),
        created_by=principal.user.id,
    )
    await set_reference(db, project, baseline, is_reference=is_reference)
    db.add(baseline)
    await db.flush()
    if is_automatic:
        await _prune(db, project)
    return baseline


async def _prune(db: AsyncSession, project: Project) -> None:
    old = await db.scalars(
        select(Baseline)
        .where(
            Baseline.project_id == project.id,
            Baseline.is_automatic,
            Baseline.is_reference.is_(False),
        )
        .order_by(Baseline.created_at.desc(), Baseline.id)
        .offset(_KEPT_AUTOMATIC)
    )
    for baseline in old:
        await db.delete(baseline)


async def restore_dates(
    db: AsyncSession,
    principal: Principal,
    project: Project,
    data: ProjectData,
    baseline: Baseline,
) -> tuple[Baseline, int]:
    """Devuelve a las tareas las fechas de la foto, guardando antes el plan actual.

    Solo toca fechas planificadas de lo que está en las dos versiones: ni resucita lo
    borrado ni quita lo nuevo. Devuelve la foto previa y cuántas tareas han cambiado.
    """
    before = {t.key: t for t in photo_of(baseline).tasks}
    tasks = await db.scalars(select(Task).where(Task.project_id == project.id))
    moved: list[Task] = []
    for task in tasks:
        old = before.get(task.key)
        if old is None or (task.planned_start, task.planned_end) == (old.start, old.end):
            continue
        apply_task_changes(task, {"planned_start": old.start, "planned_end": old.end}, data.as_of)
        task.effort_days = old.days
        moved.append(task)
    if not moved:
        raise ConflictError(f"El plan ya tiene las fechas de «{baseline.name}».")
    saved = await take_baseline(
        db,
        principal,
        project,
        data,
        automatic_name("Antes de volver a otra versión", data.as_of),
        is_automatic=True,
    )
    await announce_moves(db, principal, project, [(t.owner, t.title) for t in moved if t.owner])
    return saved, len(moved)


def automatic_name(text: str, day: dt.date) -> str:
    return f"{text} ({day:%d/%m/%Y})"
