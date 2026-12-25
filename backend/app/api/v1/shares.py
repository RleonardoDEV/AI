"""Enlaces públicos a informes: crearlos, ver cuáles hay y cortarlos."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import StringConstraints

from app.api.v1.common import ApiModel, Input, Message
from app.auth.deps import CurrentUser, Principal, Writer
from app.config import AppEnv
from app.context import Ctx, Db
from app.errors import ForbiddenError
from app.models import Report, ReportShare
from app.services.reports import ReportAccess, require_report
from app.services.shares import create_share, list_shares, revoke_share
from app.web import public_origin

router = APIRouter(tags=["informes"])


class ShareIn(Input):
    # Un enlace público siempre caduca: los que se olvidan son los que se filtran.
    days: Literal[7, 30, 90] = 30
    # Se da por otra vía. Quien reciba el enlace reenviado no podrá abrirlo.
    code: Annotated[str, StringConstraints(min_length=6, max_length=64)] | None = None


class ShareOut(ApiModel):
    id: uuid.UUID
    report_id: uuid.UUID
    report_title: str
    author: str
    is_mine: bool
    has_code: bool
    created_at: dt.datetime
    expires_at: dt.datetime
    views: int
    last_viewed_at: dt.datetime | None

    @classmethod
    def of(cls, share: ReportShare, report: Report, author: str, principal: Principal) -> ShareOut:
        return cls(
            id=share.id,
            report_id=report.id,
            report_title=report.title,
            author=author,
            is_mine=share.created_by == principal.user.id,
            has_code=share.code_hash is not None,
            created_at=share.created_at,
            expires_at=share.expires_at,
            views=share.views,
            last_viewed_at=share.last_viewed_at,
        )


class NewShareOut(ApiModel):
    share: ShareOut
    # Se enseña una sola vez: en la base solo queda su hash.
    url: str


@router.post("/reports/{report_id}/shares", status_code=201)
async def share_report(
    report_id: uuid.UUID, body: ShareIn, request: Request, principal: Writer, context: Ctx, db: Db
) -> NewShareOut:
    """Crea un enlace de solo lectura. Quien lo tenga ve lo último que se guarde."""
    if principal.tenant.is_demo and context.settings.app_env is not AppEnv.LOCAL:
        # Cualquiera podría publicar su texto bajo este dominio.
        raise ForbiddenError(
            "En la demostración no se crean enlaces públicos. Crea tu propio espacio.", code="demo"
        )
    access = await ReportAccess.load(db, principal)
    report = await require_report(db, access, report_id, write=True)
    share, secret = await create_share(db, principal, report, days=body.days, code=body.code)
    await db.commit()
    origin = public_origin(request, context.settings)
    out = ShareOut.of(share, report, principal.user.name, principal)
    return NewShareOut(share=out, url=f"{origin}/s/{secret}")


@router.get("/shares")
async def get_shares(
    principal: CurrentUser, db: Db, report_id: uuid.UUID | None = None
) -> list[ShareOut]:
    """Los enlaces que siguen abiertos: los propios o, para administración, todos."""
    rows = await list_shares(db, principal, report_id)
    return [ShareOut.of(share, report, author, principal) for share, report, author in rows]


@router.delete("/shares/{share_id}")
async def delete_share(share_id: uuid.UUID, principal: CurrentUser, db: Db) -> Message:
    await revoke_share(db, principal, share_id)
    await db.commit()
    return Message(detail="Enlace borrado. Quien lo tenga ya no puede abrirlo.")
