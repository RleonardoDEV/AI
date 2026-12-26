"""Proyectos: alta, edición, personas con acceso y vista de cartera."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.common import (
    ApiModel,
    Input,
    KpiOut,
    Message,
    SeriesPoint,
    kpi_outputs,
)
from app.api.v1.workspace import Currency
from app.auth.deps import CurrentUser, Principal, Writer
from app.authz.projects import can_edit, list_projects, require_project
from app.context import AppContext, Ctx, Db
from app.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.kpi.catalog import builtin_kpis
from app.models import (
    Alert,
    AlertStatus,
    AppUser,
    NoticeKind,
    Project,
    ProjectAccess,
    ProjectRole,
    ProjectSnapshot,
    ProjectStatus,
    Resource,
    Risk,
    utcnow,
)
from app.schemas.domain import HealthDimension, HealthStatus
from app.schemas.inputs import RiskIn, TaskIn
from app.services import audit
from app.services.events import Event
from app.services.inbox import Notice, flush_notices, notify
from app.services.kpis import current_metrics, has_mixed_currency
from app.services.mutations import commit_change, editable_project, new_plan
from app.services.projects import analyze_projects
from app.services.snapshots import load_history
from app.services.workspace import WorkspaceSettings

router = APIRouter(tags=["proyectos"])

Code = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,15}$")]
Title = Annotated[str, StringConstraints(min_length=1, max_length=160)]
Short = Annotated[str, StringConstraints(max_length=120)]


class ProjectOut(ApiModel):
    id: uuid.UUID
    code: str
    name: str
    client: str | None
    category: str | None
    description: str | None
    manager: str | None
    status: ProjectStatus
    start_date: dt.date | None
    target_end: dt.date | None
    currency: str
    is_synthetic: bool
    tracks_register: bool
    is_archived: bool
    can_edit: bool
    updated_at: dt.datetime

    @classmethod
    def of(cls, project: Project, *, can_edit: bool) -> ProjectOut:
        return cls(
            id=project.id,
            code=project.code,
            name=project.name,
            client=project.client,
            category=project.category,
            description=project.description,
            manager=project.manager,
            status=ProjectStatus(project.status),
            start_date=project.start_date,
            target_end=project.target_end,
            currency=project.currency,
            is_synthetic=project.is_synthetic,
            tracks_register=project.tracks_register,
            is_archived=project.archived_at is not None,
            can_edit=can_edit and project.archived_at is None,
            updated_at=project.updated_at,
        )


class NextMilestoneOut(ApiModel):
    title: str
    planned: dt.date
    p80: dt.date
    delay_probability: float


class ProjectSummaryOut(ProjectOut):
    """Tarjeta de cartera: todo lo que cabe en un vistazo."""

    health: HealthStatus
    dimensions: dict[HealthDimension, HealthStatus]
    # Motivo principal del estado, tal como lo da el motor de Health.
    headline: str | None
    progress_pct: float | None
    planned_progress_pct: float | None
    spi: float | None
    cpi: float | None
    delay_probability: float | None
    projected_finish: dt.date | None
    finish_p80: dt.date | None
    slip_days: int | None
    bac: float | None
    ac: float | None
    eac: float | None
    tasks_total: int
    tasks_open: int
    tasks_overdue: int
    tasks_blocked: int
    # Pendientes sin fechas ni forma de deducirlas: la previsión supone que pueden empezar ya.
    tasks_undated: int
    open_alerts: int
    next_milestone: NextMilestoneOut | None
    health_history: list[HealthStatus]
    delay_history: list[SeriesPoint]


class PortfolioOut(ApiModel):
    as_of: dt.date
    currency: str
    # False si los proyectos usan monedas distintas: sus importes no se suman.
    has_single_currency: bool
    projects: list[ProjectSummaryOut]
    kpis: list[KpiOut]
    health_counts: dict[HealthStatus, int]


class ProjectIn(Input):
    name: Title
    code: Code | None = None
    client: Short | None = None
    category: Annotated[str, StringConstraints(max_length=80)] | None = None
    description: Annotated[str, StringConstraints(max_length=4000)] | None = None
    manager: Short | None = None
    status: ProjectStatus = ProjectStatus.ACTIVE
    start_date: dt.date | None = None
    target_end: dt.date | None = None
    currency: Currency | None = None

    @model_validator(mode="after")
    def _ordered(self) -> ProjectIn:
        if self.start_date and self.target_end and self.target_end < self.start_date:
            raise ValueError("La fecha comprometida es anterior al inicio.")
        return self


class PlannedProjectIn(ProjectIn):
    tasks: list[TaskIn] = Field(min_length=1, max_length=500)
    risks: list[RiskIn] = Field(default_factory=list, max_length=100)


class ProjectPatch(Input):
    name: Title | None = None
    code: Code | None = None
    client: Short | None = None
    category: Annotated[str, StringConstraints(max_length=80)] | None = None
    description: Annotated[str, StringConstraints(max_length=4000)] | None = None
    manager: Short | None = None
    status: ProjectStatus | None = None
    start_date: dt.date | None = None
    target_end: dt.date | None = None
    currency: Currency | None = None
    tracks_register: bool | None = None


class MemberOut(ApiModel):
    user_id: uuid.UUID
    name: str
    email: str
    role: ProjectRole


class MemberIn(Input):
    role: ProjectRole = ProjectRole.EDITOR


_ROLE_SUMMARY = {
    ProjectRole.OWNER: "Puedes cambiarlo todo y decidir quién más entra.",
    ProjectRole.EDITOR: "Puedes ver y cambiar el plan, los riesgos y el presupuesto.",
    ProjectRole.VIEWER: "Puedes verlo y comentar.",
}


def _code_from(name: str) -> str:
    """«Migración del ERP» → MDE. Solo iniciales: el usuario puede cambiarlo."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", plain)
    code = "".join(w[0] for w in words[:4]) if len(words) > 1 else (words[0][:4] if words else "P")
    return code.upper()


async def free_code(db: AsyncSession, tenant_id: uuid.UUID, wanted: str) -> str:
    used = set(await db.scalars(select(Project.code).where(Project.tenant_id == tenant_id)))
    if wanted not in used:
        return wanted
    number = 2
    while f"{wanted}{number}" in used:
        number += 1
    return f"{wanted}{number}"


async def create_project(db: AsyncSession, principal: Principal, body: ProjectIn) -> Project:
    """Crea el proyecto y se lo asigna a quien lo pide. No confirma."""
    data = body.model_dump(exclude={"code", "currency"})
    tenant = principal.tenant
    if body.code and await db.scalar(
        select(Project.id).where(Project.tenant_id == tenant.id, Project.code == body.code)
    ):
        raise ConflictError(f"Ya hay un proyecto con el código {body.code}.")
    project = Project(
        **data,
        tenant_id=tenant.id,
        code=body.code or await free_code(db, tenant.id, _code_from(body.name)),
        currency=body.currency or WorkspaceSettings.of(tenant).currency,
        is_synthetic=tenant.is_demo,
    )
    db.add(project)
    await db.flush()
    db.add(
        ProjectAccess(
            tenant_id=tenant.id,
            project_id=project.id,
            user_id=principal.user.id,
            role=ProjectRole.OWNER,
        )
    )
    return project


def _headline(analysis: ProjectAnalysis) -> str | None:
    known = [d for d in analysis.health.dimensions if d.is_known and d.status.rank > 0]
    if not known:
        return None
    worst = max(known, key=lambda d: d.status.rank)
    return worst.reasons[0].text if worst.reasons else None


def summarize(
    project: Project,
    analysis: ProjectAnalysis,
    history: Sequence[ProjectSnapshot],
    *,
    can_edit: bool,
    open_alerts: int,
) -> ProjectSummaryOut:
    metrics, evm, forecast = analysis.metrics, analysis.evm, analysis.forecast
    total = metrics.get("planned_work")
    upcoming = forecast.next_milestone if forecast else None
    in_currency = evm is not None and evm.unit == "currency"
    recent = history[-11:]
    return ProjectSummaryOut(
        **ProjectOut.of(project, can_edit=can_edit).model_dump(),
        health=analysis.health.overall,
        dimensions={d.dimension: d.status for d in analysis.health.dimensions},
        headline=_headline(analysis),
        progress_pct=round(100 * evm.earned_work / total, 1) if evm and total else None,
        planned_progress_pct=(
            round(100 * evm.scheduled_work / total, 1)
            if evm and total and evm.scheduled_work is not None
            else None
        ),
        spi=evm.spi if evm else None,
        cpi=evm.cpi if evm else None,
        delay_probability=forecast.delay_probability if forecast else None,
        projected_finish=analysis.schedule.projected_finish,
        finish_p80=forecast.p80 if forecast else None,
        slip_days=analysis.schedule.slip_calendar_days,
        bac=evm.bac if evm and in_currency else None,
        ac=evm.ac if evm and in_currency else None,
        eac=evm.eac if evm and in_currency else None,
        tasks_total=int(metrics.get("tasks_total") or 0),
        tasks_open=int(metrics.get("tasks_open") or 0),
        tasks_overdue=int(metrics.get("tasks_overdue") or 0),
        tasks_blocked=int(metrics.get("tasks_blocked") or 0),
        tasks_undated=sum(n.key in analysis.network.supposed for n in analysis.network.open_nodes),
        open_alerts=open_alerts,
        next_milestone=NextMilestoneOut.model_validate(upcoming) if upcoming else None,
        health_history=[
            *(HealthStatus(s.health.get("overall", "UNKNOWN")) for s in recent),
            analysis.health.overall,
        ],
        delay_history=[
            *(
                SeriesPoint(label=s.iso_week, value=s.metrics.get("delay_probability"))
                for s in recent
            ),
            SeriesPoint(label="hoy", value=metrics.get("delay_probability")),
        ],
    )


async def _editable_ids(db: AsyncSession, principal: Principal) -> set[uuid.UUID] | None:
    """Proyectos que puede modificar. None = todos (administración)."""
    if principal.is_admin:
        return None
    if not principal.can_write:
        return set()
    return set(
        await db.scalars(
            select(ProjectAccess.project_id).where(
                ProjectAccess.user_id == principal.user.id,
                ProjectAccess.role.in_((ProjectRole.OWNER, ProjectRole.EDITOR)),
            )
        )
    )


async def summaries(
    context: AppContext, db: AsyncSession, principal: Principal, projects: Sequence[Project]
) -> list[ProjectSummaryOut]:
    ids = [p.id for p in projects]
    analyses = await analyze_projects(context, db, principal.tenant, projects)
    history = await load_history(db, ids, before=context.today())
    rows = await db.execute(
        select(Alert.project_id, func.count())
        .where(Alert.project_id.in_(ids), Alert.status == AlertStatus.ACTIVE)
        .group_by(Alert.project_id)
    )
    counts: dict[uuid.UUID, int] = {project_id: count for project_id, count in rows}  # noqa: C416
    editable = await _editable_ids(db, principal)
    return [
        summarize(
            p,
            analyses[p.id],
            history[p.id],
            can_edit=editable is None or p.id in editable,
            open_alerts=counts.get(p.id, 0),
        )
        for p in projects
    ]


@router.get("/portfolio")
async def read_portfolio(principal: CurrentUser, context: Ctx, db: Db) -> PortfolioOut:
    projects = await list_projects(db, principal)
    items = await summaries(context, db, principal, projects)
    figures = await current_metrics(context, db, principal.tenant, projects)
    counts = dict.fromkeys(HealthStatus, 0)
    for item in items:
        counts[item.health] += 1
    return PortfolioOut(
        as_of=context.today(),
        currency=(
            projects[0].currency if projects else WorkspaceSettings.of(principal.tenant).currency
        ),
        has_single_currency=not has_mixed_currency(projects),
        projects=items,
        kpis=kpi_outputs(list(builtin_kpis().values()), figures.now, figures.past, figures.same),
        health_counts=counts,
    )


@router.get("/projects")
async def read_projects(principal: CurrentUser, db: Db, archived: bool = False) -> list[ProjectOut]:
    """Lista ligera, sin cálculos: para menús y selectores."""
    projects = await list_projects(db, principal, include_archived=archived)
    editable = await _editable_ids(db, principal)
    return [
        ProjectOut.of(p, can_edit=editable is None or p.id in editable)
        for p in projects
        if not archived or p.archived_at is not None
    ]


@router.post("/projects", status_code=201)
async def add_project(body: ProjectIn, principal: Writer, context: Ctx, db: Db) -> ProjectOut:
    project = await create_project(db, principal, body)
    await commit_change(context, db, principal, project, "project.created")
    return ProjectOut.of(project, can_edit=True)


@router.post("/projects/from-plan", status_code=201)
async def add_planned_project(
    body: PlannedProjectIn, principal: Writer, context: Ctx, db: Db
) -> ProjectOut:
    """Crea un proyecto con su plan y sus riesgos: todo o nada."""
    project = await create_project(
        db, principal, ProjectIn.model_validate(body.model_dump(exclude={"tasks", "risks"}))
    )
    today, tenant_id = context.today(), project.tenant_id
    db.add_all(new_plan(project, body.tasks, today))
    # Quien figura como responsable pasa a formar parte del equipo.
    owners = dict.fromkeys(t.owner for t in body.tasks if t.owner)
    db.add_all(
        Resource(tenant_id=tenant_id, project_id=project.id, name=name, allocation_pct=100.0)
        for name in owners
    )
    for number, risk in enumerate(body.risks, start=1):
        fields = {**risk.model_dump(), "identified_on": risk.identified_on or today}
        db.add(Risk(tenant_id=tenant_id, project_id=project.id, key=f"R-{number}", **fields))
    await commit_change(
        context,
        db,
        principal,
        project,
        "project.created",
        tasks=len(body.tasks),
        risks=len(body.risks),
    )
    return ProjectOut.of(project, can_edit=True)


@router.get("/projects/{project_id}")
async def read_project(project_id: uuid.UUID, principal: CurrentUser, db: Db) -> ProjectOut:
    project = await require_project(db, principal, project_id)
    return ProjectOut.of(project, can_edit=await can_edit(db, principal, project_id))


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: uuid.UUID, body: ProjectPatch, principal: Writer, context: Ctx, db: Db
) -> ProjectOut:
    project = await editable_project(db, principal, project_id)
    changes = body.model_dump(exclude_unset=True)
    for required in ("name", "code", "status", "currency", "tracks_register"):
        if required in changes and changes[required] is None:
            del changes[required]
    code = changes.get("code")
    if code and code != project.code:
        taken = select(Project.id).where(
            Project.tenant_id == principal.tenant.id, Project.code == code
        )
        if await db.scalar(taken):
            raise ConflictError(f"Ya hay un proyecto con el código {code}.")
    for name, value in changes.items():
        setattr(project, name, value)
    if project.start_date and project.target_end and project.target_end < project.start_date:
        raise InvalidError("La fecha comprometida es anterior al inicio.")
    await commit_change(context, db, principal, project, "project.updated", fields=sorted(changes))
    return ProjectOut.of(project, can_edit=True)


async def _owned_project(db: Db, principal: Principal, project_id: uuid.UUID) -> Project:
    """Archivar, borrar o compartir exige ser responsable o administrador."""
    project = await require_project(db, principal, project_id, write=True)
    if principal.is_admin:
        return project
    role = await db.scalar(
        select(ProjectAccess.role).where(
            ProjectAccess.project_id == project_id, ProjectAccess.user_id == principal.user.id
        )
    )
    if role != ProjectRole.OWNER:
        raise ForbiddenError("Solo quien es responsable del proyecto puede hacer esto.")
    return project


@router.post("/projects/{project_id}/archive")
async def archive_project(
    project_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> ProjectOut:
    project = await _owned_project(db, principal, project_id)
    project.archived_at = project.archived_at or utcnow()
    await commit_change(context, db, principal, project, "project.archived")
    return ProjectOut.of(project, can_edit=True)


@router.post("/projects/{project_id}/restore")
async def restore_project(
    project_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> ProjectOut:
    project = await _owned_project(db, principal, project_id)
    project.archived_at = None
    await commit_change(context, db, principal, project, "project.restored")
    return ProjectOut.of(project, can_edit=True)


@router.delete("/projects/{project_id}")
async def delete_project(project_id: uuid.UUID, principal: Writer, context: Ctx, db: Db) -> Message:
    """Borrado definitivo. Obliga a archivar antes para que no sea un accidente."""
    project = await _owned_project(db, principal, project_id)
    if project.archived_at is None:
        raise ConflictError("Archiva el proyecto antes de borrarlo.")
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="project.deleted",
        code=project.code,
    )
    await db.execute(delete(Project).where(Project.id == project.id))
    await db.commit()
    context.events.publish(principal.tenant.id, Event("project", project_id))
    return Message(detail="Proyecto borrado.")


@router.get("/projects/{project_id}/members")
async def list_members(project_id: uuid.UUID, principal: CurrentUser, db: Db) -> list[MemberOut]:
    project = await require_project(db, principal, project_id)
    rows = await db.execute(
        select(ProjectAccess, AppUser)
        .join(AppUser, AppUser.id == ProjectAccess.user_id)
        .where(ProjectAccess.project_id == project.id)
        .order_by(AppUser.name)
    )
    return [
        MemberOut(user_id=u.id, name=u.name, email=u.email, role=ProjectRole(a.role))
        for a, u in rows
    ]


@router.put("/projects/{project_id}/members/{user_id}")
async def set_member(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MemberIn,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> MemberOut:
    project = await _owned_project(db, principal, project_id)
    user = await db.scalar(
        select(AppUser).where(AppUser.id == user_id, AppUser.tenant_id == principal.tenant.id)
    )
    if user is None:
        raise NotFoundError("Esta persona no existe.")
    access = await db.get(ProjectAccess, (project.id, user.id))
    if access is None:
        access = ProjectAccess(tenant_id=project.tenant_id, project_id=project.id, user_id=user.id)
        db.add(access)
        await notify(
            db,
            project.tenant_id,
            {user.id} - {principal.user.id},
            Notice(
                kind=NoticeKind.ACCESS,
                title=f"{principal.user.name} te ha dado acceso a «{project.name}»",
                body=_ROLE_SUMMARY[body.role],
                link=f"/projects/{project.id}",
                project_id=project.id,
                actor=principal.user.name,
            ),
        )
    access.role = body.role
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="project.shared",
        project_id=project.id,
        target=str(user.id),
        role=body.role.value,
    )
    await db.commit()
    flush_notices(context, db, principal.tenant.id)
    return MemberOut(user_id=user.id, name=user.name, email=user.email, role=body.role)


@router.delete("/projects/{project_id}/members/{user_id}")
async def remove_member(
    project_id: uuid.UUID, user_id: uuid.UUID, principal: Writer, db: Db
) -> Message:
    project = await _owned_project(db, principal, project_id)
    await db.execute(
        delete(ProjectAccess).where(
            ProjectAccess.project_id == project.id, ProjectAccess.user_id == user_id
        )
    )
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="project.unshared",
        project_id=project.id,
        target=str(user_id),
    )
    await db.commit()
    return Message(detail="Acceso retirado.")
