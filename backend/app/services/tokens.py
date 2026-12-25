"""Claves personales de lectura para otras aplicaciones.

Como las sesiones, solo se guarda su hash y se enseñan una vez. Desactivar a la
persona o borrar la clave corta el acceso en el acto.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.auth.sessions import hash_token, new_token
from app.models import AppUser, PersonalToken, Tenant, TokenKind, utcnow

# Prefijo reconocible: los detectores de secretos lo encuentran si se filtra.
PREFIX = {TokenKind.MCP: "atl_mcp_", TokenKind.CALENDAR: "atl_cal_"}
MAX_TOKENS = 20
_TOUCH_EVERY = dt.timedelta(minutes=10)


def issue_token(
    db: AsyncSession, principal: Principal, kind: TokenKind, name: str, days: int | None
) -> tuple[PersonalToken, str]:
    """(ficha, clave en claro). No confirma la transacción."""
    secret = PREFIX[kind] + new_token()
    token = PersonalToken(
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        kind=kind,
        name=name,
        token_hash=hash_token(secret),
        hint=secret[-4:],
        expires_at=utcnow() + dt.timedelta(days=days) if days else None,
    )
    db.add(token)
    return token, secret


async def resolve_token(db: AsyncSession, secret: str, kind: TokenKind) -> Principal | None:
    """A quién representa la clave, si vale para esto. Una de calendario no sirve para MCP."""
    if not secret.startswith(PREFIX[kind]):
        return None
    row = (
        await db.execute(
            select(PersonalToken, AppUser, Tenant)
            .join(AppUser, AppUser.id == PersonalToken.user_id)
            .join(Tenant, Tenant.id == AppUser.tenant_id)
            .where(PersonalToken.token_hash == hash_token(secret), PersonalToken.kind == kind)
        )
    ).one_or_none()
    if row is None:
        return None
    token, user, tenant = row
    now = utcnow()
    if not user.is_active or (token.expires_at is not None and token.expires_at <= now):
        return None
    if token.last_used_at is None or now - token.last_used_at > _TOUCH_EVERY:
        token.last_used_at = now
        await db.commit()
    return Principal(user=user, tenant=tenant, session_id=token.id)
