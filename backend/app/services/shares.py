"""Enlaces para que alguien sin cuenta lea un informe.

El enlace es la llave: en la base solo queda su hash. Enseña lo último que se guardó y
vale mientras quien lo creó siga pudiendo ver todo lo que el informe cuenta.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.auth.passwords import hash_password
from app.auth.sessions import hash_token, new_token
from app.errors import ConflictError, ForbiddenError, NotFoundError
from app.models import AppUser, Report, ReportShare, Tenant, utcnow
from app.services import audit
from app.services.reports import ReportAccess
from app.services.workspace import WorkspaceSettings

MAX_SHARES = 10


@dataclass(frozen=True, slots=True)
class Shared:
    share: ReportShare
    report: Report
    tenant: Tenant


def _record(db: AsyncSession, principal: Principal, report: Report, what: str, **more: int) -> None:
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action=f"report.{what}",
        project_id=report.project_id,
        report_id=str(report.id),
        **more,
    )


async def create_share(
    db: AsyncSession, principal: Principal, report: Report, *, days: int, code: str | None
) -> tuple[ReportShare, str]:
    """Devuelve también la parte secreta de la dirección, que no se vuelve a saber."""
    if not WorkspaceSettings.of(principal.tenant).allow_sharing:
        raise ForbiddenError(
            "Administración ha desactivado los enlaces públicos en este espacio.", code="sharing"
        )
    now = utcnow()
    count = await db.scalar(
        select(func.count(ReportShare.id)).where(
            ReportShare.report_id == report.id, ReportShare.expires_at > now
        )
    )
    if (count or 0) >= MAX_SHARES:
        raise ConflictError(f"Este informe ya tiene {MAX_SHARES} enlaces. Borra alguno antes.")
    secret = new_token()
    share = ReportShare(
        id=uuid.uuid4(),
        tenant_id=principal.tenant.id,
        report_id=report.id,
        token_hash=hash_token(secret),
        code_hash=hash_password(code) if code else None,
        created_by=principal.user.id,
        created_at=now,
        expires_at=now + dt.timedelta(days=days),
        views=0,
    )
    db.add(share)
    _record(db, principal, report, "shared", days=days, has_code=bool(code))
    return share, secret


async def list_shares(
    db: AsyncSession, principal: Principal, report_id: uuid.UUID | None = None
) -> list[tuple[ReportShare, Report, str]]:
    """Los que siguen abiertos, con su informe y quién lo creó. Administración los ve todos."""
    query = (
        select(ReportShare, Report, AppUser.name)
        .join(Report, Report.id == ReportShare.report_id)
        .join(AppUser, AppUser.id == ReportShare.created_by)
        .where(ReportShare.tenant_id == principal.tenant.id, ReportShare.expires_at > utcnow())
        .order_by(ReportShare.created_at.desc())
    )
    if not principal.is_admin:
        query = query.where(ReportShare.created_by == principal.user.id)
    if report_id is not None:
        query = query.where(ReportShare.report_id == report_id)
    return [(share, report, name) for share, report, name in await db.execute(query)]


async def revoke_share(db: AsyncSession, principal: Principal, share_id: uuid.UUID) -> None:
    found = [row for row in await list_shares(db, principal) if row[0].id == share_id]
    if not found:
        raise NotFoundError("Este enlace ya no existe.")
    share, report, _ = found[0]
    _record(db, principal, report, "unshared")
    await db.delete(share)


async def find_shared(db: AsyncSession, secret: str) -> Shared | None:
    """Lo que hay detrás del enlace, si todavía se puede enseñar."""
    row = (
        await db.execute(
            select(ReportShare, Report, AppUser, Tenant)
            .join(Report, Report.id == ReportShare.report_id)
            .join(AppUser, AppUser.id == ReportShare.created_by)
            .join(Tenant, Tenant.id == ReportShare.tenant_id)
            .where(
                ReportShare.token_hash == hash_token(secret),
                ReportShare.expires_at > utcnow(),
                AppUser.is_active.is_(True),
            )
        )
    ).first()
    if row is None:
        return None
    share, report, author, tenant = row
    if not WorkspaceSettings.of(tenant).allow_sharing:
        return None
    access = await ReportAccess.load(db, Principal(author, tenant, author.id))
    return Shared(share, report, tenant) if access.can_see(report) else None
