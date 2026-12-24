"""Paneles personalizables."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.common import ApiModel, Input, Message
from app.auth.deps import CurrentUser, Principal, Writer
from app.charts.engine import run_chart
from app.charts.library import dashboard_templates
from app.charts.rows import ChartSource
from app.charts.spec import ChartError, ChartSpec
from app.context import AppContext, Ctx, Db
from app.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from app.models import AppUser, Dashboard
from app.services import audit
from app.services.dashboards import template_widgets
from app.services.events import Event
from app.services.kpis import workspace_kpis

router = APIRouter(prefix="/dashboards", tags=["paneles"])

Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Note = Annotated[str, StringConstraints(max_length=240)]


class Widget(Input):
    id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{4,40}$")]
    kind: Literal["chart", "text"] = "chart"
    # Columnas que ocupa, de 4. En pantallas estrechas se adapta solo.
    width: int = Field(default=2, ge=1, le=4)
    title: Annotated[str, StringConstraints(max_length=120)] | None = None
    text: Annotated[str, StringConstraints(max_length=2000)] | None = None
    spec: ChartSpec | None = None

    @model_validator(mode="after")
    def _has_content(self) -> Widget:
        if self.kind == "chart" and self.spec is None:
            raise ValueError("El gráfico no tiene definición.")
        return self


class DashboardOut(ApiModel):
    id: uuid.UUID
    name: str
    description: str | None
    owner: str
    is_shared: bool
    is_mine: bool
    can_edit: bool
    version: int
    updated_at: dt.datetime
    widget_count: int


class DashboardDetailOut(DashboardOut):
    widgets: list[Widget]


class TemplateOut(ApiModel):
    key: str
    name: str
    description: str
    widget_count: int


class DashboardIn(Input):
    name: Name
    description: Note | None = None
    is_shared: bool = False
    # Clave de plantilla. Con ella no hacen falta widgets.
    template: str | None = Field(default=None, max_length=40)
    widgets: list[Widget] = Field(default_factory=list, max_length=40)


class DashboardUpdate(Input):
    name: Name
    description: Note | None = None
    is_shared: bool
    widgets: list[Widget] = Field(max_length=40)
    # Versión sobre la que se editó: si otra persona guardó antes, se avisa.
    version: int


def _out(item: Dashboard, owner: str, principal: Principal) -> DashboardDetailOut:
    is_mine = item.owner_id == principal.user.id
    return DashboardDetailOut(
        id=item.id,
        name=item.name,
        description=item.description,
        owner=owner,
        is_shared=item.is_shared,
        is_mine=is_mine,
        can_edit=principal.is_admin or (is_mine and principal.can_write),
        version=item.version,
        updated_at=item.updated_at,
        widget_count=len(item.widgets),
        widgets=[Widget.model_validate(w) for w in item.widgets],
    )


async def _find(
    db: AsyncSession, principal: Principal, dashboard_id: uuid.UUID
) -> tuple[Dashboard, str]:
    row = (
        await db.execute(
            select(Dashboard, AppUser.name)
            .join(AppUser, AppUser.id == Dashboard.owner_id)
            .where(
                Dashboard.id == dashboard_id,
                Dashboard.tenant_id == principal.tenant.id,
                or_(Dashboard.is_shared.is_(True), Dashboard.owner_id == principal.user.id),
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Este panel no existe o ya no se comparte contigo.")
    return row[0], row[1]


async def _editable(
    db: AsyncSession, principal: Principal, dashboard_id: uuid.UUID
) -> tuple[Dashboard, str]:
    item, owner = await _find(db, principal, dashboard_id)
    if not principal.is_admin and item.owner_id != principal.user.id:
        raise ForbiddenError("Solo quien creó el panel puede cambiarlo. Duplícalo para adaptarlo.")
    return item, owner


async def _checked(
    context: AppContext, db: AsyncSession, principal: Principal, widgets: list[Widget]
) -> list[dict[str, object]]:
    """Valida cada gráfico contra el catálogo antes de guardarlo."""
    if len({w.id for w in widgets}) != len(widgets):
        raise InvalidError("Hay widgets con el mismo identificador.")
    kpis = await workspace_kpis(db, principal.tenant.id)
    empty = ChartSource(today=context.today(), slices=(), names={}, kpis=kpis)
    for widget in widgets:
        if widget.kind != "chart" or widget.spec is None:
            continue
        try:
            run_chart(widget.spec, empty)
        except ChartError as exc:
            raise InvalidError(f"«{widget.title or 'Gráfico'}»: {exc}", code="chart") from exc
    return [
        {
            **w.model_dump(mode="json", exclude={"spec"}),
            "spec": w.spec.model_dump(mode="json", exclude_defaults=True) if w.spec else None,
        }
        for w in widgets
    ]


def _notify(context: AppContext, principal: Principal, *, shared: bool) -> None:
    if shared:
        context.events.publish(principal.tenant.id, Event("dashboards"))


@router.get("")
async def list_dashboards(principal: CurrentUser, db: Db) -> list[DashboardOut]:
    rows = await db.execute(
        select(Dashboard, AppUser.name)
        .join(AppUser, AppUser.id == Dashboard.owner_id)
        .where(
            Dashboard.tenant_id == principal.tenant.id,
            or_(Dashboard.is_shared.is_(True), Dashboard.owner_id == principal.user.id),
        )
        .order_by(Dashboard.created_at, Dashboard.name)
    )
    return [DashboardOut.model_validate(_out(item, owner, principal)) for item, owner in rows]


@router.get("/templates")
async def list_templates(_: CurrentUser) -> list[TemplateOut]:
    return [
        TemplateOut(key=t.key, name=t.name, description=t.description, widget_count=len(t.widgets))
        for t in dashboard_templates().values()
    ]


@router.post("", status_code=201)
async def add_dashboard(
    body: DashboardIn, principal: Writer, context: Ctx, db: Db
) -> DashboardDetailOut:
    if body.template is not None:
        template = dashboard_templates().get(body.template)
        if template is None:
            raise InvalidError("Esta plantilla no existe.")
        widgets = template_widgets(template)
    else:
        widgets = await _checked(context, db, principal, body.widgets)
    item = Dashboard(
        tenant_id=principal.tenant.id,
        name=body.name,
        description=body.description,
        owner_id=principal.user.id,
        is_shared=body.is_shared,
        widgets=widgets,
    )
    db.add(item)
    audit.record(
        db, tenant_id=principal.tenant.id, user_id=principal.user.id, action="dashboard.created"
    )
    await db.commit()
    _notify(context, principal, shared=item.is_shared)
    return _out(item, principal.user.name, principal)


@router.get("/{dashboard_id}")
async def read_dashboard(
    dashboard_id: uuid.UUID, principal: CurrentUser, db: Db
) -> DashboardDetailOut:
    item, owner = await _find(db, principal, dashboard_id)
    return _out(item, owner, principal)


@router.put("/{dashboard_id}")
async def update_dashboard(
    dashboard_id: uuid.UUID, body: DashboardUpdate, principal: Writer, context: Ctx, db: Db
) -> DashboardDetailOut:
    item, owner = await _editable(db, principal, dashboard_id)
    if item.version != body.version:
        raise ConflictError(
            "Alguien ha cambiado este panel mientras lo editabas. Recárgalo antes de guardar.",
            code="version",
        )
    was_shared = item.is_shared
    item.widgets = await _checked(context, db, principal, body.widgets)
    item.name, item.description, item.is_shared = body.name, body.description, body.is_shared
    audit.record(
        db, tenant_id=principal.tenant.id, user_id=principal.user.id, action="dashboard.updated"
    )
    await db.commit()
    _notify(context, principal, shared=was_shared or item.is_shared)
    return _out(item, owner, principal)


@router.post("/{dashboard_id}/duplicate", status_code=201)
async def duplicate_dashboard(
    dashboard_id: uuid.UUID, principal: Writer, db: Db
) -> DashboardDetailOut:
    """Copia propia y privada, para adaptar un panel ajeno sin tocarlo."""
    source, _ = await _find(db, principal, dashboard_id)
    copy = Dashboard(
        tenant_id=principal.tenant.id,
        name=f"{source.name[:110]} (copia)",
        description=source.description,
        owner_id=principal.user.id,
        is_shared=False,
        widgets=source.widgets,
    )
    db.add(copy)
    await db.commit()
    return _out(copy, principal.user.name, principal)


@router.delete("/{dashboard_id}")
async def delete_dashboard(
    dashboard_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    item, _ = await _editable(db, principal, dashboard_id)
    shared = item.is_shared
    await db.delete(item)
    audit.record(
        db, tenant_id=principal.tenant.id, user_id=principal.user.id, action="dashboard.deleted"
    )
    await db.commit()
    _notify(context, principal, shared=shared)
    return Message(detail="Panel borrado.")
