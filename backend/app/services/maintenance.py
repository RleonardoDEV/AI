"""Trabajo periódico: foto semanal, alertas, avisos y borrado por retención."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid

import structlog
from sqlalchemy import delete, select

from app.context import AppContext
from app.dev.demo.seed import purge_demos
from app.formatting import long_date
from app.intelligence.grading import plural
from app.models import (
    AppUser,
    AuditLog,
    Conversation,
    Document,
    Invitation,
    NoticeKind,
    Notification,
    OneTimeKey,
    PersonalToken,
    Project,
    ProjectStatus,
    ReportShare,
    RoutineRun,
    Tenant,
    UserRole,
    UserSession,
    utcnow,
)
from app.services.alerts import evaluate_alerts
from app.services.events import Event
from app.services.goals import settle_goals
from app.services.inbox import Notice, announce_alerts, flush_notices, notify
from app.services.projects import analyze_projects
from app.services.snapshots import ensure_snapshot, load_history

_INTERVAL_SECONDS = 3600.0
# Días que faltan cuando se avisa de que caduca el certificado para entrar con Microsoft. El
# primer aviso da tiempo a pedir otro.
_CERTIFICATE_NOTICES = (-1, 0, 7, 30)
log = structlog.get_logger(__name__)


async def _warn_certificate(context: AppContext, tenant_id: uuid.UUID) -> None:
    """Cuando caduca no puede entrar nadie, tampoco quien tendría que cambiarlo aquí."""
    expires = context.entra.certificate_expires if context.entra else None
    if expires is None:
        return
    left = (expires - context.today()).days
    stage = next((days for days in _CERTIFICATE_NOTICES if left <= days), None)
    if stage is None:
        return
    group = f"certificate:{expires}:{stage}"
    async with context.db.sessions() as db:
        said = select(Notification.id).where(
            Notification.tenant_id == tenant_id, Notification.group_key == group
        )
        if await db.scalar(said.limit(1)):
            return
        admins = await db.scalars(
            select(AppUser.id).where(
                AppUser.tenant_id == tenant_id,
                AppUser.role == UserRole.ADMIN,
                AppUser.is_active.is_(True),
            )
        )
        if left < 0:
            state = "ha caducado"
            body = (
                "Las sesiones abiertas siguen, pero nadie puede volver a entrar hasta que se "
                "cambie en el servidor."
            )
        else:
            state = f"caduca en {plural(left, 'día', 'días')}" if left else "caduca hoy"
            body = f"Si no se cambia antes, nadie podrá entrar después del {long_date(expires)}."
        await notify(
            db,
            tenant_id,
            admins,
            Notice(
                kind=NoticeKind.ACCESS,
                title=f"El certificado para entrar con Microsoft {state}",
                body=body,
                link="/settings/people",
                is_priority=True,
                group=group,
            ),
        )
        await db.commit()
        flush_notices(context, db, tenant_id)


async def _refresh_tenant(context: AppContext, tenant_id: uuid.UUID) -> None:
    today = context.today()
    async with context.db.sessions() as db:
        tenant = await db.get(Tenant, tenant_id)
        if tenant is None:
            return
        projects = (
            await db.scalars(
                select(Project).where(
                    Project.tenant_id == tenant.id,
                    Project.archived_at.is_(None),
                    Project.status != ProjectStatus.CLOSED,
                )
            )
        ).all()
        analyses = await analyze_projects(context, db, tenant, projects)
        history = await load_history(db, [p.id for p in projects], before=today)
        changed = []
        for project in projects:
            analysis = analyses[project.id]
            if not analysis.data.tasks:
                # Un proyecto vacío no tiene nada que recordar todavía.
                continue
            await ensure_snapshot(db, project, analysis, today)
            raised = await evaluate_alerts(db, project, analysis, history[project.id], today)
            if raised:
                changed.append(project.id)
                await announce_alerts(db, project, raised)
        await settle_goals(context, db, tenant)
        await db.commit()
        flush_notices(context, db, tenant.id)
    for project_id in changed:
        context.events.publish(tenant.id, Event("alerts", project_id))


async def _purge(context: AppContext) -> None:
    settings, now = context.settings, utcnow()
    async with context.db.sessions() as db:
        await db.execute(delete(UserSession).where(UserSession.expires_at < now))
        await db.execute(delete(Invitation).where(Invitation.expires_at < now))
        await db.execute(delete(OneTimeKey).where(OneTimeKey.expires_at < now))
        await db.execute(delete(PersonalToken).where(PersonalToken.expires_at < now))
        await db.execute(delete(ReportShare).where(ReportShare.expires_at < now))
        for model, column, days in (
            (AuditLog, AuditLog.created_at, settings.audit_retention_days),
            (Conversation, Conversation.updated_at, settings.conversation_retention_days),
            (Document, Document.updated_at, settings.chunk_retention_days),
            (Notification, Notification.created_at, settings.notice_retention_days),
            (RoutineRun, RoutineRun.created_at, settings.notice_retention_days),
        ):
            await db.execute(delete(model).where(column < now - dt.timedelta(days=days)))
        await purge_demos(db)
        await db.commit()


async def run_maintenance(context: AppContext) -> None:
    async with context.db.sessions() as db:
        # Las copias de demostración viven un día: ni acumulan histórico ni avisan.
        tenants = (await db.scalars(select(Tenant.id).where(Tenant.is_demo.is_(False)))).all()
    for tenant_id in tenants:
        for step in (_warn_certificate, _refresh_tenant):
            try:
                await step(context, tenant_id)
            except Exception:
                # Un espacio con problemas no puede dejar sin alertas a los demás.
                log.exception("maintenance.tenant_failed", tenant_id=str(tenant_id))
    await _purge(context)


async def maintenance_loop(context: AppContext) -> None:
    while True:
        try:
            await run_maintenance(context)
        except Exception:
            log.exception("maintenance.failed")
        await asyncio.sleep(_INTERVAL_SECONDS)
