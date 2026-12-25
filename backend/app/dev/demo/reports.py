"""Informes de ejemplo: se montan con el mismo código que los de verdad."""

from __future__ import annotations

import structlog
from sqlalchemy import select

from app.auth.deps import Principal
from app.context import AppContext
from app.models import AppUser, Project, ReportStatus
from app.schemas.inputs import ReportIn
from app.services.reports import create_report

log = structlog.get_logger(__name__)

# Plantilla, proyecto (vacío = cartera) y si ya está cerrado.
_SAMPLES = (("portfolio", None, False), ("steering", "ERP", True), ("weekly", "PORTAL", False))


async def add_reports(context: AppContext, visitor: Principal) -> None:
    """Deja hechos unos informes para que haya qué abrir. Si falla, la demo se abre igual."""
    try:
        async with context.db.sessions() as db:
            mine = Project.tenant_id == visitor.tenant.id
            projects = {p.code: p for p in await db.scalars(select(Project).where(mine))}
            people = await db.scalars(select(AppUser).where(AppUser.tenant_id == visitor.tenant.id))
            authors = {p.name: p.id for p in people}
            for template, code, is_closed in _SAMPLES:
                chosen = [projects[code]] if code else []
                body = ReportIn(template=template, project_ids=[p.id for p in chosen])
                report = await create_report(context, db, visitor, body)
                if chosen:
                    report.created_by = authors.get(chosen[0].manager or "", visitor.user.id)
                if is_closed:
                    report.status = ReportStatus.FINAL
                await db.flush()
            await db.commit()
    except Exception:
        log.exception("demo.reports_failed")
