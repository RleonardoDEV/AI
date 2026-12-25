"""Bandeja personal: lo que pide una respuesta y lo que solo informa."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, model_validator
from sqlalchemy import ColumnElement, and_, func, or_, select, update

from app.api.v1.common import ApiModel, Input
from app.auth.deps import CurrentUser, Principal
from app.authz.projects import visible_projects
from app.context import Ctx, Db
from app.models import NoticeKind, Notification, Project, utcnow
from app.services.events import Event

router = APIRouter(prefix="/inbox", tags=["bandeja"])

_MAX_LISTED = 200


class NoticeOut(ApiModel):
    id: uuid.UUID
    kind: NoticeKind
    title: str
    body: str
    link: str
    actor: str | None
    project_id: uuid.UUID | None
    project_code: str | None
    is_priority: bool
    # Cuántos avisos seguidos sobre lo mismo resume este.
    count: int
    created_at: dt.datetime
    read_at: dt.datetime | None
    snoozed_until: dt.datetime | None


class InboxCountsOut(ApiModel):
    priority: int
    other: int


class InboxOut(ApiModel):
    unread: InboxCountsOut
    items: list[NoticeOut]


class InboxAction(Input):
    """Qué hacer con unos avisos, o con todos los que están a la vista."""

    action: Literal["read", "unread", "archive", "restore", "snooze"]
    ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=_MAX_LISTED)
    # Con `ids` vacío, todos los de esta pestaña.
    priority: bool | None = None
    until: dt.datetime | None = None

    @model_validator(mode="after")
    def _complete(self) -> InboxAction:
        if (self.action == "snooze") != (self.until is not None):
            raise ValueError("Indica hasta cuándo se pospone.")
        if self.until is not None and self.until.tzinfo is None:
            raise ValueError("La fecha necesita zona horaria.")
        return self


def _mine(principal: Principal) -> ColumnElement[bool]:
    """Los propios y de proyectos que se siguen viendo: un acceso retirado los oculta."""
    visible = visible_projects(principal).subquery()
    return and_(
        Notification.user_id == principal.user.id,
        or_(Notification.project_id.is_(None), Notification.project_id.in_(select(visible.c.id))),
    )


def _awake() -> ColumnElement[bool]:
    return or_(Notification.snoozed_until.is_(None), Notification.snoozed_until <= utcnow())


async def _counts(db: Db, principal: Principal) -> InboxCountsOut:
    rows = await db.execute(
        select(Notification.is_priority, func.count())
        .where(
            _mine(principal),
            _awake(),
            Notification.read_at.is_(None),
            Notification.archived_at.is_(None),
        )
        .group_by(Notification.is_priority)
    )
    found = {bool(is_priority): count for is_priority, count in rows}
    return InboxCountsOut(priority=found.get(True, 0), other=found.get(False, 0))


@router.get("")
async def read_inbox(
    principal: CurrentUser, db: Db, state: Literal["open", "snoozed", "archived"] = "open"
) -> InboxOut:
    query = (
        select(Notification, Project.code)
        .outerjoin(Project, Project.id == Notification.project_id)
        .where(_mine(principal))
        .order_by(Notification.created_at.desc())
        .limit(_MAX_LISTED)
    )
    if state == "archived":
        query = query.where(Notification.archived_at.is_not(None))
    else:
        query = query.where(Notification.archived_at.is_(None))
        query = query.where(_awake() if state == "open" else ~_awake())
    items = []
    for notice, code in await db.execute(query):
        fields = {n: getattr(notice, n) for n in NoticeOut.model_fields if n != "project_code"}
        items.append(NoticeOut(**fields, project_code=code))
    return InboxOut(unread=await _counts(db, principal), items=items)


@router.get("/unread")
async def read_unread(principal: CurrentUser, db: Db) -> InboxCountsOut:
    """Solo las cifras, para el distintivo del menú."""
    return await _counts(db, principal)


@router.post("")
async def change_inbox(
    body: InboxAction, principal: CurrentUser, context: Ctx, db: Db
) -> InboxCountsOut:
    now = utcnow()
    changes: dict[str, dict[str, dt.datetime | None]] = {
        "read": {"read_at": now},
        "unread": {"read_at": None},
        "archive": {"archived_at": now, "read_at": now},
        "restore": {"archived_at": None, "snoozed_until": None},
        # Al volver, vuelve como nuevo.
        "snooze": {"snoozed_until": body.until, "read_at": None},
    }
    chosen = [Notification.user_id == principal.user.id]
    if body.ids is not None:
        chosen.append(Notification.id.in_(body.ids))
    else:
        chosen += [Notification.archived_at.is_(None), _awake()]
        if body.priority is not None:
            chosen.append(Notification.is_priority.is_(body.priority))
    await db.execute(
        update(Notification)
        .where(*chosen)
        .values(**changes[body.action])
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    # Los demás dispositivos de la misma persona se ponen al día.
    context.events.publish(principal.tenant.id, Event("inbox", user_id=principal.user.id))
    return await _counts(db, principal)
