"""El plan en el tiempo: líneas base, reajuste de fechas y copia como plantilla."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field, StringConstraints
from sqlalchemy import select

from app.api.v1.common import ApiModel, Input, Message
from app.api.v1.projects import Code, ProjectIn, ProjectOut, Title, create_project
from app.auth.deps import CurrentUser, Writer
from app.authz.projects import require_project
from app.context import Ctx, Db
from app.errors import ConflictError, InvalidError
from app.intelligence.schedule.compare import ChangeKind, summarize
from app.intelligence.schedule.replan import Move, MoveReason, ReplanOptions
from app.models import AppUser, Baseline, Project
from app.services.baselines import (
    compare_with,
    list_baselines,
    photo_of,
    require_baseline,
    restore_dates,
    set_reference,
    take_baseline,
)
from app.services.duplicate import Mover, Part, copy_plan, plan_of, plan_origin
from app.services.mutations import commit_change, editable_project
from app.services.projects import analyze_project
from app.services.replanning import ReplanPreview, apply_replan, preview_replan
from app.services.workspace import WorkspaceSettings

router = APIRouter(prefix="/projects/{project_id}", tags=["plan"])

Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]
TaskKey = Annotated[str, StringConstraints(max_length=40)]


# ── Líneas base ─────────────────────────────────────────────────────────────
class BaselineOut(ApiModel):
    id: uuid.UUID
    name: str
    taken_on: dt.date
    created_at: dt.datetime
    author: str | None
    # La guardó el sistema antes de mover fechas.
    is_automatic: bool
    # Contra ella se mide si el proyecto va al día.
    is_reference: bool
    tasks: int
    end: dt.date | None
    hours: float | None

    @classmethod
    def of(cls, baseline: Baseline, author: str | None) -> BaselineOut:
        photo = photo_of(baseline)
        return cls(
            id=baseline.id,
            name=baseline.name,
            taken_on=baseline.taken_on,
            created_at=baseline.created_at,
            author=author,
            is_automatic=baseline.is_automatic,
            is_reference=baseline.is_reference,
            tasks=sum(not t.milestone for t in photo.tasks),
            end=photo.end,
            hours=photo.hours,
        )


class BaselineIn(Input):
    name: Name
    # Sin valor, lo es si todavía no hay ninguna.
    is_reference: bool | None = None


class BaselinePatch(Input):
    name: Name | None = None
    is_reference: bool | None = None


class PlannedTaskOut(ApiModel):
    title: str
    owner: str | None
    start: dt.date | None
    end: dt.date | None
    hours: float | None


class TaskChangeOut(ApiModel):
    key: str
    title: str
    milestone: bool
    kinds: list[ChangeKind]
    before: PlannedTaskOut | None
    after: PlannedTaskOut | None
    # Días laborables que se ha movido el fin planificado.
    days: int | None
    # Cuándo acabó o cuándo se prevé que acabe.
    finish: dt.date | None


class BudgetChangeOut(ApiModel):
    category: str
    before: float
    after: float


class ComparisonOut(ApiModel):
    baseline: BaselineOut
    summary: list[str]
    changes: list[TaskChangeOut]
    unchanged: int
    end_before: dt.date | None
    end_after: dt.date | None
    end_days: int | None
    projected_end: dt.date | None
    hours_before: float | None
    hours_after: float | None
    hours_added: float
    hours_removed: float
    hours_revised: float
    budget: list[BudgetChangeOut]


class RestoredOut(ApiModel):
    moved: int
    # Foto del plan que había justo antes, por si hay que volver.
    saved: BaselineOut


async def _authors(db: Db, baselines: list[Baseline]) -> dict[uuid.UUID, str]:
    ids = {b.created_by for b in baselines if b.created_by}
    rows = await db.execute(select(AppUser.id, AppUser.name).where(AppUser.id.in_(ids)))
    return {user_id: name for user_id, name in rows}  # noqa: C416


async def _out(db: Db, baseline: Baseline) -> BaselineOut:
    authors = await _authors(db, [baseline])
    return BaselineOut.of(baseline, authors.get(baseline.created_by or uuid.uuid4()))


@router.get("/baselines")
async def read_baselines(
    project_id: uuid.UUID, principal: CurrentUser, db: Db
) -> list[BaselineOut]:
    project = await require_project(db, principal, project_id)
    found = list(await list_baselines(db, project))
    authors = await _authors(db, found)
    return [BaselineOut.of(b, authors.get(b.created_by) if b.created_by else None) for b in found]


@router.post("/baselines", status_code=201)
async def add_baseline(
    project_id: uuid.UUID, body: BaselineIn, principal: Writer, context: Ctx, db: Db
) -> BaselineOut:
    """Guarda el plan de hoy para poder compararlo después."""
    project = await editable_project(db, principal, project_id)
    analysis = await analyze_project(context, db, principal.tenant, project)
    baseline = await take_baseline(
        db, principal, project, analysis.data, body.name, is_reference=body.is_reference
    )
    await commit_change(
        context, db, principal, project, "baseline.created", baseline_id=str(baseline.id)
    )
    return await _out(db, baseline)


@router.patch("/baselines/{baseline_id}")
async def change_baseline(
    project_id: uuid.UUID,
    baseline_id: uuid.UUID,
    body: BaselinePatch,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> BaselineOut:
    project = await editable_project(db, principal, project_id)
    baseline = await require_baseline(db, project, baseline_id)
    baseline.name = body.name or baseline.name
    if body.is_reference is not None:
        await set_reference(db, project, baseline, is_reference=body.is_reference)
    await commit_change(
        context, db, principal, project, "baseline.updated", baseline_id=str(baseline.id)
    )
    return await _out(db, baseline)


@router.delete("/baselines/{baseline_id}")
async def delete_baseline(
    project_id: uuid.UUID, baseline_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    project = await editable_project(db, principal, project_id)
    baseline = await require_baseline(db, project, baseline_id)
    await db.delete(baseline)
    await commit_change(
        context, db, principal, project, "baseline.deleted", baseline_id=str(baseline.id)
    )
    return Message(detail="Línea base borrada.")


@router.get("/baselines/{baseline_id}/comparison")
async def read_comparison(
    project_id: uuid.UUID, baseline_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> ComparisonOut:
    """Qué ha cambiado en el plan desde que se guardó."""
    project = await require_project(db, principal, project_id)
    baseline = await require_baseline(db, project, baseline_id)
    analysis = await analyze_project(context, db, principal.tenant, project)
    calendar = WorkspaceSettings.of(principal.tenant).calendar()
    result = compare_with(baseline, project, analysis, calendar)
    return ComparisonOut(
        baseline=await _out(db, baseline),
        summary=list(summarize(result, project.currency)),
        changes=[TaskChangeOut.model_validate(c) for c in result.changes],
        unchanged=result.unchanged,
        end_before=result.before.end,
        end_after=result.after.end,
        end_days=result.end_days,
        projected_end=result.projected_end,
        hours_before=result.before.hours,
        hours_after=result.after.hours,
        hours_added=result.hours_added,
        hours_removed=result.hours_removed,
        hours_revised=result.hours_revised,
        budget=[BudgetChangeOut.model_validate(b) for b in result.budget],
    )


@router.post("/baselines/{baseline_id}/restore")
async def restore_baseline(
    project_id: uuid.UUID, baseline_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> RestoredOut:
    """Devuelve a las tareas las fechas de la línea base. Guarda antes el plan actual."""
    project = await editable_project(db, principal, project_id)
    baseline = await require_baseline(db, project, baseline_id)
    analysis = await analyze_project(context, db, principal.tenant, project)
    saved, moved = await restore_dates(db, principal, project, analysis.data, baseline)
    await commit_change(
        context,
        db,
        principal,
        project,
        "baseline.restored",
        baseline_id=str(baseline.id),
        moved=moved,
    )
    return RestoredOut(moved=moved, saved=await _out(db, saved))


# ── Reajuste ────────────────────────────────────────────────────────────────
class ReplanIn(Input):
    # Adelanta lo que no espera a nadie. Sin esto solo se retrasa lo necesario.
    pull_forward: bool = False
    # Tareas que no se mueven.
    keep: list[TaskKey] = Field(default_factory=list, max_length=500)

    def options(self) -> ReplanOptions:
        return ReplanOptions(pull_forward=self.pull_forward, keep=frozenset(self.keep))


class ReplanApplyIn(ReplanIn):
    # Versión del plan sobre la que se calculó lo que se está aceptando.
    revision: Annotated[str, StringConstraints(max_length=32)]
    as_of: dt.date


class OutlookOut(ApiModel):
    planned_end: dt.date | None
    projected_end: dt.date | None
    committed_end: dt.date | None
    delay_probability: float | None
    p80: dt.date | None
    overloaded_weeks: int


class MoveOut(ApiModel):
    key: str
    title: str
    owner: str | None
    milestone: bool
    start_before: dt.date | None
    end_before: dt.date | None
    start: dt.date
    end: dt.date
    # Días laborables que se mueve el fin. Vacío si no tenía fecha.
    days: int | None
    reason: MoveReason
    detail: str

    @classmethod
    def of(cls, move: Move) -> MoveOut:
        return cls(
            key=move.key,
            title=move.title,
            owner=move.owner,
            milestone=move.milestone,
            start_before=move.before[0],
            end_before=move.before[1],
            start=move.after[0],
            end=move.after[1],
            days=move.days,
            reason=move.reason,
            detail=move.detail,
        )


class ReplanOut(ApiModel):
    revision: str
    as_of: dt.date
    before: OutlookOut
    after: OutlookOut
    moves: list[MoveOut]
    # Tareas abiertas que se quedan como estaban.
    kept: int
    notes: list[str]
    warnings: list[str]
    assumptions: list[str]

    @classmethod
    def of(cls, preview: ReplanPreview, project: Project, as_of: dt.date) -> ReplanOut:
        result = preview.result
        return cls(
            revision=project.revision,
            as_of=as_of,
            before=OutlookOut.model_validate(preview.before),
            after=OutlookOut.model_validate(preview.after),
            moves=[MoveOut.of(m) for m in result.moves],
            kept=result.kept,
            notes=list(preview.notes),
            warnings=list(result.warnings),
            assumptions=list(result.assumptions),
        )


@router.post("/replan/preview")
async def read_replan(
    project_id: uuid.UUID, body: ReplanIn, principal: CurrentUser, context: Ctx, db: Db
) -> ReplanOut:
    """Fechas que se pueden cumplir para lo que queda por hacer. No modifica nada."""
    project = await require_project(db, principal, project_id)
    analysis = await analyze_project(context, db, principal.tenant, project)
    settings = WorkspaceSettings.of(principal.tenant)
    preview = await preview_replan(project, analysis, settings, body.options())
    return ReplanOut.of(preview, project, analysis.data.as_of)


@router.post("/replan")
async def replan_project(
    project_id: uuid.UUID, body: ReplanApplyIn, principal: Writer, context: Ctx, db: Db
) -> RestoredOut:
    """Aplica el reajuste que se ha revisado, y guarda antes una línea base."""
    project = await editable_project(db, principal, project_id)
    if (body.revision, body.as_of) != (project.revision, context.today()):
        raise ConflictError("El plan ha cambiado desde que se calculó. Vuelve a revisarlo.")
    analysis = await analyze_project(context, db, principal.tenant, project)
    result, saved = await apply_replan(context, db, principal, project, analysis, body.options())
    return RestoredOut(moved=len(result.moves), saved=await _out(db, saved))


# ── Copia ───────────────────────────────────────────────────────────────────
class DuplicateIn(Input):
    name: Title
    code: Code | None = None
    # Primer día del plan nuevo. Las demás fechas se mueven con él.
    start_date: dt.date
    include: list[Part] = Field(default_factory=lambda: [Part.TEAM], max_length=len(Part))


@router.post("/duplicate", status_code=201)
async def duplicate_project(
    project_id: uuid.UUID, body: DuplicateIn, principal: Writer, context: Ctx, db: Db
) -> ProjectOut:
    """Crea un proyecto con el mismo plan en otras fechas y sin nada empezado."""
    source = await require_project(db, principal, project_id)
    tasks = await plan_of(db, source)
    calendar = WorkspaceSettings.of(principal.tenant).calendar()
    start = calendar.on_or_after(body.start_date)
    mover = Mover(calendar, plan_origin(source, tasks) or start, start)
    if abs(mover.workdays) > 10_000:
        raise InvalidError("Esa fecha está demasiado lejos del plan original.")
    copy = await create_project(
        db,
        principal,
        ProjectIn(
            name=body.name,
            code=body.code,
            client=source.client,
            category=source.category,
            description=source.description,
            manager=source.manager if Part.TEAM in body.include else None,
            start_date=start,
            target_end=mover.day(source.target_end) if source.target_end else None,
            currency=source.currency,
        ),
    )
    copy.is_synthetic = copy.is_synthetic or source.is_synthetic
    await copy_plan(db, source, copy, tasks, mover, body.include, context.today())
    await commit_change(
        context, db, principal, copy, "project.created", copied_from=source.code, tasks=len(tasks)
    )
    return ProjectOut.of(copy, can_edit=True)
