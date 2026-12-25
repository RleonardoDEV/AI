"""Alertas de tendencia: consulta, reconocimiento y silenciado."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field, StringConstraints
from sqlalchemy import ColumnElement, select

from app.api.v1.common import AlertOut, ApiModel, Input, Message
from app.auth.deps import CurrentUser, Principal, Writer
from app.authz.projects import require_project, visible_projects
from app.context import Ctx, Db
from app.errors import InvalidError, NotFoundError
from app.intelligence.warning.engine import warning_rules
from app.models import Alert, AlertMute, AlertStatus, Project
from app.services import audit
from app.services.alerts import add_history
from app.services.events import Event

router = APIRouter(tags=["alertas"])

_MAX_MUTE_DAYS = 90


class MuteIn(Input):
    rule_id: str = Field(max_length=60)
    # Silenciar sin motivo es como se pierde una alerta importante.
    reason: Annotated[str, StringConstraints(min_length=3, max_length=240)]
    until: dt.date


class MuteOut(ApiModel):
    project_id: uuid.UUID
    project_name: str
    rule_id: str
    title: str
    reason: str
    until: dt.date


@router.get("/alerts")
async def list_alerts(
    principal: CurrentUser,
    db: Db,
    state: Literal["open", "all"] = "open",
    project_id: uuid.UUID | None = None,
) -> list[AlertOut]:
    visible = visible_projects(principal).subquery()
    query = (
        select(Alert, Project.code, Project.name)
        .join(Project, Project.id == Alert.project_id)
        .where(Alert.project_id.in_(select(visible.c.id)), Project.archived_at.is_(None))
        .order_by(Alert.created_at.desc())
        .limit(200)
    )
    if state == "open":
        query = query.where(Alert.status != AlertStatus.RESOLVED)
    if project_id is not None:
        query = query.where(Alert.project_id == project_id)
    rows = (await db.execute(query)).all()
    order = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    alerts = [AlertOut.of(a, code=code, name=name) for a, code, name in rows]
    return sorted(
        alerts, key=lambda a: (a.status == "RESOLVED", a.status != "ACTIVE", order[a.severity])
    )


async def _find(db: Db, principal: Principal, alert_id: uuid.UUID) -> tuple[Alert, Project]:
    alert = await db.scalar(
        select(Alert).where(Alert.id == alert_id, Alert.tenant_id == principal.tenant.id)
    )
    if alert is None:
        raise NotFoundError("Esta alerta ya no existe.")
    return alert, await require_project(db, principal, alert.project_id, write=True)


@router.post("/alerts/{alert_id}/{action}")
async def change_alert(
    alert_id: uuid.UUID,
    action: Literal["acknowledge", "resolve", "reopen"],
    principal: Writer,
    context: Ctx,
    db: Db,
) -> AlertOut:
    alert, project = await _find(db, principal, alert_id)
    status, verb = {
        "acknowledge": (AlertStatus.ACKNOWLEDGED, "acknowledged"),
        "resolve": (AlertStatus.RESOLVED, "resolved"),
        "reopen": (AlertStatus.ACTIVE, "reopened"),
    }[action]
    alert.status = status
    add_history(alert, verb, by=principal.user.name)
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action=f"alert.{verb}",
        project_id=project.id,
        rule=alert.rule_id,
    )
    await db.commit()
    context.events.publish(principal.tenant.id, Event("alerts", project.id))
    return AlertOut.of(alert, code=project.code, name=project.name)


async def _mutes(db: Db, today: dt.date, only: ColumnElement[bool]) -> list[MuteOut]:
    titles = {r.id: r.title for r in warning_rules()}
    rows = await db.execute(
        select(AlertMute, Project.name)
        .join(Project, Project.id == AlertMute.project_id)
        .where(only, AlertMute.until >= today)
        .order_by(AlertMute.until, Project.name)
    )
    return [
        MuteOut(
            project_id=mute.project_id,
            project_name=name,
            rule_id=mute.rule_id,
            title=titles.get(mute.rule_id, mute.rule_id),
            reason=mute.reason,
            until=mute.until,
        )
        for mute, name in rows
    ]


@router.get("/mutes")
async def list_all_mutes(principal: CurrentUser, context: Ctx, db: Db) -> list[MuteOut]:
    """Lo que está en silencio en cualquier proyecto: callar algo no es esconderlo."""
    visible = visible_projects(principal).subquery()
    own = AlertMute.project_id.in_(select(visible.c.id)) & Project.archived_at.is_(None)
    return await _mutes(db, context.today(), own)


@router.get("/projects/{project_id}/mutes")
async def list_mutes(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> list[MuteOut]:
    project = await require_project(db, principal, project_id)
    return await _mutes(db, context.today(), AlertMute.project_id == project.id)


@router.post("/projects/{project_id}/mutes", status_code=201)
async def add_mute(
    project_id: uuid.UUID, body: MuteIn, principal: Writer, context: Ctx, db: Db
) -> MuteOut:
    project = await require_project(db, principal, project_id, write=True)
    titles = {r.id: r.title for r in warning_rules()}
    if body.rule_id not in titles:
        raise InvalidError("Esa regla de alerta no existe.")
    today = context.today()
    if not today < body.until <= today + dt.timedelta(days=_MAX_MUTE_DAYS):
        raise InvalidError(f"El silencio dura entre 1 y {_MAX_MUTE_DAYS} días.")
    mute = await db.scalar(
        select(AlertMute).where(
            AlertMute.project_id == project.id, AlertMute.rule_id == body.rule_id
        )
    )
    if mute is None:
        mute = AlertMute(tenant_id=project.tenant_id, project_id=project.id, rule_id=body.rule_id)
        db.add(mute)
    mute.reason, mute.until, mute.user_id = body.reason, body.until, principal.user.id
    live = await db.scalars(
        select(Alert).where(
            Alert.project_id == project.id,
            Alert.rule_id == body.rule_id,
            Alert.status == AlertStatus.ACTIVE,
        )
    )
    for alert in live:
        alert.status = AlertStatus.ACKNOWLEDGED
        add_history(alert, "muted", by=principal.user.name)
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="alert.muted",
        project_id=project.id,
        rule=body.rule_id,
        until=body.until.isoformat(),
    )
    await db.commit()
    context.events.publish(principal.tenant.id, Event("alerts", project.id))
    return MuteOut(
        project_id=project.id,
        project_name=project.name,
        rule_id=body.rule_id,
        title=titles[body.rule_id],
        reason=body.reason,
        until=body.until,
    )


@router.delete("/projects/{project_id}/mutes/{rule_id}")
async def remove_mute(project_id: uuid.UUID, rule_id: str, principal: Writer, db: Db) -> Message:
    project = await require_project(db, principal, project_id, write=True)
    mute = await db.scalar(
        select(AlertMute).where(AlertMute.project_id == project.id, AlertMute.rule_id == rule_id)
    )
    if mute is not None:
        await db.delete(mute)
        await db.commit()
    return Message(detail="La regla vuelve a avisar.")
