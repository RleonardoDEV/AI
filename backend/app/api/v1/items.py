"""Contenido de un proyecto: tareas, riesgos, registro, equipo y presupuesto."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import select

from app.api.v1.common import ApiModel, Input, Message
from app.auth.deps import CurrentUser, Writer
from app.authz.projects import require_project
from app.context import Ctx, Db
from app.errors import ConflictError
from app.models import BudgetEntry, CommentTarget, RegisterItem, Resource, Risk, Task
from app.schemas.domain import Level, RegisterKind, RegisterStatus, RiskStatus, TaskStatus
from app.schemas.inputs import (
    Amount,
    CheckItem,
    Hours,
    Label,
    Person,
    RegisterIn,
    RegisterPatch,
    RiskIn,
    RiskPatch,
    TaskIn,
    TaskPatch,
)
from app.services.inbox import announce_owner, announce_ready
from app.services.mutations import (
    KEY_PREFIX,
    apply_register_changes,
    apply_resource_changes,
    apply_task_changes,
    check_dependencies,
    child,
    commit_change,
    editable_project,
    forget_comments,
    forget_dependency,
    next_key,
    next_position,
    rename_person,
)

router = APIRouter(prefix="/projects/{project_id}", tags=["contenido"])


def _changes(body: Input, *required: str) -> dict[str, Any]:
    """Campos enviados. Los obligatorios no se pueden vaciar."""
    data = body.model_dump(exclude_unset=True, mode="python")
    return {k: v for k, v in data.items() if not (v is None and k in required)}


# ── Tareas ──────────────────────────────────────────────────────────────────
class TaskOut(ApiModel):
    id: uuid.UUID
    key: str
    title: str
    description: str | None
    phase: str | None
    owner: str | None
    status: TaskStatus
    priority: Level | None
    planned_start: dt.date | None
    planned_end: dt.date | None
    actual_start: dt.date | None
    actual_end: dt.date | None
    progress_pct: float | None
    estimated_hours: float | None
    actual_hours: float | None
    milestone: bool
    critical: bool
    blocked_since: dt.date | None
    blocked_reason: str | None
    depends_on: list[str]
    checklist: list[CheckItem]
    position: float
    updated_at: dt.datetime


class BulkTaskPatch(Input):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    # Solo campos que tienen sentido para varias tareas a la vez.
    status: TaskStatus | None = None
    owner: Person | None = None
    phase: Label | None = None
    priority: Level | None = None

    @model_validator(mode="after")
    def _something(self) -> BulkTaskPatch:
        if self.model_fields_set <= {"ids"}:
            raise ValueError("Indica qué quieres cambiar.")
        return self


@router.get("/tasks")
async def list_tasks(project_id: uuid.UUID, principal: CurrentUser, db: Db) -> list[TaskOut]:
    project = await require_project(db, principal, project_id)
    tasks = await db.scalars(
        select(Task).where(Task.project_id == project.id).order_by(Task.position, Task.key)
    )
    return [TaskOut.model_validate(t) for t in tasks]


@router.post("/tasks", status_code=201)
async def add_task(
    project_id: uuid.UUID, body: TaskIn, principal: Writer, context: Ctx, db: Db
) -> TaskOut:
    project = await editable_project(db, principal, project_id)
    key = body.key or await next_key(db, Task, project.id, "T")
    if body.key and await db.scalar(
        select(Task.id).where(Task.project_id == project.id, Task.key == key)
    ):
        raise ConflictError(f"Ya hay una tarea con el código {key}.")
    task = Task(
        tenant_id=project.tenant_id,
        project_id=project.id,
        key=key,
        status=TaskStatus.NOT_STARTED,
        position=await next_position(db, project.id),
        depends_on=await check_dependencies(db, project, key, body.depends_on, ()),
    )
    fields = body.model_dump(exclude={"key", "depends_on"}, exclude_none=True)
    apply_task_changes(task, fields, context.today())
    db.add(task)
    await announce_owner(
        db, principal, project, CommentTarget.TASK, [(key, task.title)], task.owner
    )
    await commit_change(context, db, principal, project, "task.created", key=key)
    return TaskOut.model_validate(task)


@router.patch("/tasks")
async def update_tasks(
    project_id: uuid.UUID, body: BulkTaskPatch, principal: Writer, context: Ctx, db: Db
) -> list[TaskOut]:
    project = await editable_project(db, principal, project_id)
    tasks = (
        await db.scalars(select(Task).where(Task.project_id == project.id, Task.id.in_(body.ids)))
    ).all()
    changes = _changes(body, "status")
    changes.pop("ids")
    given, finished = [], set()
    for task in tasks:
        owner, status = task.owner, task.status
        apply_task_changes(task, changes, context.today())
        if task.owner != owner:
            given.append((task.key, task.title))
        if task.status != status and task.status == TaskStatus.DONE:
            finished.add(task.key)
    await announce_owner(db, principal, project, CommentTarget.TASK, given, body.owner)
    await announce_ready(db, principal, project, finished)
    await commit_change(
        context, db, principal, project, "task.updated", count=len(tasks), fields=sorted(changes)
    )
    return [TaskOut.model_validate(t) for t in tasks]


@router.patch("/tasks/{task_id}")
async def update_task(
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    body: TaskPatch,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> TaskOut:
    project = await editable_project(db, principal, project_id)
    task = await child(db, Task, project, task_id)
    changes = _changes(
        body, "title", "status", "milestone", "critical", "depends_on", "checklist", "position"
    )
    owner, status = task.owner, task.status
    if "depends_on" in changes:
        changes["depends_on"] = await check_dependencies(
            db, project, task.key, changes["depends_on"], task.depends_on or ()
        )
    apply_task_changes(task, changes, context.today())
    if task.owner != owner:
        await announce_owner(
            db, principal, project, CommentTarget.TASK, [(task.key, task.title)], task.owner
        )
    if task.status != status and task.status == TaskStatus.DONE:
        await announce_ready(db, principal, project, {task.key})
    await commit_change(
        context, db, principal, project, "task.updated", key=task.key, fields=sorted(changes)
    )
    return TaskOut.model_validate(task)


@router.delete("/tasks/{task_id}")
async def delete_task(
    project_id: uuid.UUID, task_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    project = await editable_project(db, principal, project_id)
    task = await child(db, Task, project, task_id)
    await forget_dependency(db, project, task.key)
    await forget_comments(db, project, CommentTarget.TASK, task.key)
    await db.delete(task)
    await commit_change(context, db, principal, project, "task.deleted", key=task.key)
    return Message(detail="Tarea borrada.")


# ── Riesgos ─────────────────────────────────────────────────────────────────
class RiskOut(ApiModel):
    id: uuid.UUID
    key: str
    description: str
    category: str | None
    probability: Level | None
    impact: Level | None
    owner: str | None
    status: RiskStatus
    mitigation: str | None
    identified_on: dt.date | None
    due_date: dt.date | None


@router.get("/risks")
async def list_risks(project_id: uuid.UUID, principal: CurrentUser, db: Db) -> list[RiskOut]:
    project = await require_project(db, principal, project_id)
    rows = await db.scalars(select(Risk).where(Risk.project_id == project.id).order_by(Risk.key))
    return [RiskOut.model_validate(r) for r in rows]


@router.post("/risks", status_code=201)
async def add_risk(
    project_id: uuid.UUID, body: RiskIn, principal: Writer, context: Ctx, db: Db
) -> RiskOut:
    project = await editable_project(db, principal, project_id)
    key = await next_key(db, Risk, project.id, "R")
    risk = Risk(tenant_id=project.tenant_id, project_id=project.id, key=key, **body.model_dump())
    risk.identified_on = risk.identified_on or context.today()
    db.add(risk)
    await announce_owner(
        db, principal, project, CommentTarget.RISK, [(key, risk.description)], risk.owner
    )
    await commit_change(context, db, principal, project, "risk.created", key=key)
    return RiskOut.model_validate(risk)


@router.patch("/risks/{risk_id}")
async def update_risk(
    project_id: uuid.UUID,
    risk_id: uuid.UUID,
    body: RiskPatch,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> RiskOut:
    project = await editable_project(db, principal, project_id)
    risk = await child(db, Risk, project, risk_id)
    changes, owner = _changes(body, "description", "status"), risk.owner
    for name, value in changes.items():
        setattr(risk, name, value)
    if risk.owner != owner:
        await announce_owner(
            db, principal, project, CommentTarget.RISK, [(risk.key, risk.description)], risk.owner
        )
    await commit_change(
        context, db, principal, project, "risk.updated", key=risk.key, fields=sorted(changes)
    )
    return RiskOut.model_validate(risk)


@router.delete("/risks/{risk_id}")
async def delete_risk(
    project_id: uuid.UUID, risk_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    project = await editable_project(db, principal, project_id)
    risk = await child(db, Risk, project, risk_id)
    await forget_comments(db, project, CommentTarget.RISK, risk.key)
    await db.delete(risk)
    await commit_change(context, db, principal, project, "risk.deleted", key=risk.key)
    return Message(detail="Riesgo borrado.")


# ── Registro: incidencias, cambios y decisiones ─────────────────────────────
class RegisterOut(ApiModel):
    id: uuid.UUID
    key: str
    kind: RegisterKind
    title: str
    detail: str | None
    status: RegisterStatus
    severity: Level | None
    owner: str | None
    raised_on: dt.date | None
    due_date: dt.date | None
    closed_on: dt.date | None
    impact_days: float | None
    impact_cost: float | None
    reopened: int
    from_customer: bool


@router.get("/register")
async def list_register(project_id: uuid.UUID, principal: CurrentUser, db: Db) -> list[RegisterOut]:
    project = await require_project(db, principal, project_id)
    rows = await db.scalars(
        select(RegisterItem)
        .where(RegisterItem.project_id == project.id)
        .order_by(RegisterItem.raised_on.desc(), RegisterItem.key)
    )
    return [RegisterOut.model_validate(r) for r in rows]


@router.post("/register", status_code=201)
async def add_register_item(
    project_id: uuid.UUID, body: RegisterIn, principal: Writer, context: Ctx, db: Db
) -> RegisterOut:
    project = await editable_project(db, principal, project_id)
    key = await next_key(db, RegisterItem, project.id, KEY_PREFIX[body.kind])
    item = RegisterItem(
        tenant_id=project.tenant_id,
        project_id=project.id,
        key=key,
        kind=body.kind,
        status=RegisterStatus.OPEN,
        reopened=0,
    )
    fields = body.model_dump(exclude={"kind"})
    fields["raised_on"] = body.raised_on or context.today()
    apply_register_changes(item, fields, context.today())
    # Empezar a registrar es lo que da sentido a medir calidad, alcance y cliente.
    project.tracks_register = True
    db.add(item)
    await announce_owner(
        db, principal, project, CommentTarget.REGISTER, [(key, item.title)], item.owner
    )
    await commit_change(context, db, principal, project, "register.created", key=key)
    return RegisterOut.model_validate(item)


@router.patch("/register/{item_id}")
async def update_register_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    body: RegisterPatch,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> RegisterOut:
    project = await editable_project(db, principal, project_id)
    item = await child(db, RegisterItem, project, item_id)
    changes, owner = _changes(body, "title", "status", "from_customer"), item.owner
    apply_register_changes(item, changes, context.today())
    if item.owner != owner:
        await announce_owner(
            db, principal, project, CommentTarget.REGISTER, [(item.key, item.title)], item.owner
        )
    await commit_change(
        context, db, principal, project, "register.updated", key=item.key, fields=sorted(changes)
    )
    return RegisterOut.model_validate(item)


@router.delete("/register/{item_id}")
async def delete_register_item(
    project_id: uuid.UUID, item_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    project = await editable_project(db, principal, project_id)
    item = await child(db, RegisterItem, project, item_id)
    await forget_comments(db, project, CommentTarget.REGISTER, item.key)
    await db.delete(item)
    await commit_change(context, db, principal, project, "register.deleted", key=item.key)
    return Message(detail="Entrada borrada.")


# ── Equipo ──────────────────────────────────────────────────────────────────
class AbsenceIO(Input):
    start: dt.date
    end: dt.date
    reason: Annotated[str, StringConstraints(max_length=80)] | None = None

    @model_validator(mode="after")
    def _ordered(self) -> AbsenceIO:
        if self.end < self.start:
            raise ValueError("La ausencia termina antes de empezar.")
        return self


class ResourceOut(ApiModel):
    id: uuid.UUID
    name: str
    role: str | None
    allocation_pct: float | None
    available_from: dt.date | None
    available_to: dt.date | None
    key_resource: bool
    absences: list[AbsenceIO]

    @classmethod
    def of(cls, item: Resource) -> ResourceOut:
        return cls(
            id=item.id,
            name=item.name,
            role=item.role,
            allocation_pct=item.allocation_pct,
            available_from=item.available_from,
            available_to=item.available_to,
            key_resource=item.key_resource,
            absences=[
                AbsenceIO(start=a["from"], end=a["to"], reason=a.get("reason"))
                for a in item.absences or ()
            ],
        )


class ResourceFields(Input):
    role: Label | None = None
    allocation_pct: Annotated[float, Field(ge=0, le=200)] | None = None
    available_from: dt.date | None = None
    available_to: dt.date | None = None


class ResourceIn(ResourceFields):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    key_resource: bool = False
    absences: list[AbsenceIO] = Field(default_factory=list, max_length=60)


class ResourcePatch(ResourceFields):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)] | None = None
    key_resource: bool | None = None
    absences: list[AbsenceIO] | None = Field(default=None, max_length=60)


def _absences(items: list[AbsenceIO]) -> list[dict[str, Any]]:
    ordered = sorted(items, key=lambda a: a.start)
    return [
        {"from": a.start.isoformat(), "to": a.end.isoformat(), "reason": a.reason} for a in ordered
    ]


@router.get("/resources")
async def list_resources(
    project_id: uuid.UUID, principal: CurrentUser, db: Db
) -> list[ResourceOut]:
    project = await require_project(db, principal, project_id)
    rows = await db.scalars(
        select(Resource).where(Resource.project_id == project.id).order_by(Resource.name)
    )
    return [ResourceOut.of(r) for r in rows]


async def _forbid_duplicate_name(db: Db, project_id: uuid.UUID, name: str) -> None:
    if await db.scalar(
        select(Resource.id).where(Resource.project_id == project_id, Resource.name == name)
    ):
        raise ConflictError(f"{name} ya está en el equipo.")


@router.post("/resources", status_code=201)
async def add_resource(
    project_id: uuid.UUID, body: ResourceIn, principal: Writer, context: Ctx, db: Db
) -> ResourceOut:
    project = await editable_project(db, principal, project_id)
    await _forbid_duplicate_name(db, project.id, body.name)
    item = Resource(tenant_id=project.tenant_id, project_id=project.id)
    fields = body.model_dump(exclude={"absences"})
    apply_resource_changes(item, {**fields, "absences": _absences(body.absences)})
    db.add(item)
    await commit_change(context, db, principal, project, "resource.created")
    return ResourceOut.of(item)


@router.patch("/resources/{resource_id}")
async def update_resource(
    project_id: uuid.UUID,
    resource_id: uuid.UUID,
    body: ResourcePatch,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> ResourceOut:
    project = await editable_project(db, principal, project_id)
    item = await child(db, Resource, project, resource_id)
    changes = _changes(body, "name", "key_resource", "absences")
    if body.absences is not None:
        changes["absences"] = _absences(body.absences)
        # El detalle de ausencias sustituye al total importado de Excel.
        item.absence_days = None
    name = changes.get("name")
    if name and name != item.name:
        await _forbid_duplicate_name(db, project.id, name)
        await rename_person(db, project, item.name, name)
    apply_resource_changes(item, changes)
    await commit_change(context, db, principal, project, "resource.updated", fields=sorted(changes))
    return ResourceOut.of(item)


@router.delete("/resources/{resource_id}")
async def delete_resource(
    project_id: uuid.UUID, resource_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    project = await editable_project(db, principal, project_id)
    item = await child(db, Resource, project, resource_id)
    await db.delete(item)
    await commit_change(context, db, principal, project, "resource.deleted")
    return Message(detail="Persona retirada del equipo. Sus tareas conservan el nombre.")


# ── Presupuesto ─────────────────────────────────────────────────────────────
class BudgetOut(ApiModel):
    id: uuid.UUID
    item: str
    category: str | None
    period: str | None
    planned_amount: float | None
    actual_amount: float | None
    planned_hours: float | None
    actual_hours: float | None
    currency: str | None


class BudgetFields(Input):
    category: Label | None = None
    period: Annotated[str, StringConstraints(max_length=20)] | None = None
    planned_amount: Amount | None = None
    actual_amount: Amount | None = None
    planned_hours: Hours | None = None
    actual_hours: Hours | None = None


class BudgetIn(BudgetFields):
    item: Annotated[str, StringConstraints(min_length=1, max_length=160)]


class BudgetPatch(BudgetFields):
    item: Annotated[str, StringConstraints(min_length=1, max_length=160)] | None = None


@router.get("/budget")
async def list_budget(project_id: uuid.UUID, principal: CurrentUser, db: Db) -> list[BudgetOut]:
    project = await require_project(db, principal, project_id)
    rows = await db.scalars(
        select(BudgetEntry)
        .where(BudgetEntry.project_id == project.id)
        .order_by(BudgetEntry.period, BudgetEntry.category, BudgetEntry.item)
    )
    return [BudgetOut.model_validate(r) for r in rows]


@router.post("/budget", status_code=201)
async def add_budget_entry(
    project_id: uuid.UUID, body: BudgetIn, principal: Writer, context: Ctx, db: Db
) -> BudgetOut:
    project = await editable_project(db, principal, project_id)
    entry = BudgetEntry(
        tenant_id=project.tenant_id,
        project_id=project.id,
        currency=project.currency,
        **body.model_dump(),
    )
    db.add(entry)
    await commit_change(context, db, principal, project, "budget.created")
    return BudgetOut.model_validate(entry)


@router.patch("/budget/{entry_id}")
async def update_budget_entry(
    project_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: BudgetPatch,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> BudgetOut:
    project = await editable_project(db, principal, project_id)
    entry = await child(db, BudgetEntry, project, entry_id)
    changes = _changes(body, "item")
    for name, value in changes.items():
        setattr(entry, name, value)
    await commit_change(context, db, principal, project, "budget.updated", fields=sorted(changes))
    return BudgetOut.model_validate(entry)


@router.delete("/budget/{entry_id}")
async def delete_budget_entry(
    project_id: uuid.UUID, entry_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    project = await editable_project(db, principal, project_id)
    entry = await child(db, BudgetEntry, project, entry_id)
    await db.delete(entry)
    await commit_change(context, db, principal, project, "budget.deleted")
    return Message(detail="Partida borrada.")
