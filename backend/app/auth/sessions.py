"""Sesiones opacas y revocables.

El token es aleatorio y en la base solo queda su hash. A diferencia de un JWT,
cerrar una sesión o desactivar a una persona tiene efecto en el acto.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppUser, Invitation, Tenant, UserSession, utcnow

COOKIE_NAME = "atalaya_session"
# Cabecera que un formulario de otra web no puede añadir. Con la cookie
# SameSite=Lax es la segunda barrera contra CSRF.
CLIENT_HEADER = "x-atalaya-client"
_TOUCH_EVERY = dt.timedelta(minutes=10)
INVITATION_TTL = dt.timedelta(days=7)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


_SYSTEMS = (
    # Antes los que se hacen pasar por otro: un iPhone dice «like Mac OS X».
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("CrOS", "ChromeOS"),
    ("Mac OS X", "macOS"),
    ("Linux", "Linux"),
)
_BROWSERS = (
    ("Edg", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser", "Samsung Internet"),
    ("Firefox/", "Firefox"),
    ("FxiOS", "Firefox"),
    ("CriOS", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)


def device_name(user_agent: str, *, client: str) -> str | None:
    """«Firefox en Windows». Es lo único que se guarda de lo que dice el navegador."""
    system = next((name for mark, name in _SYSTEMS if mark in user_agent), None)
    if client == "native":
        return f"Aplicación en {system}" if system else "Aplicación"
    browser = next((name for mark, name in _BROWSERS if mark in user_agent), None)
    return " en ".join(filter(None, (browser, system))) or None


async def open_session(
    db: AsyncSession, user: AppUser, *, client: str, ttl_days: int, user_agent: str = ""
) -> str:
    token = new_token()
    now = utcnow()
    user.last_login_at = now
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            client=client[:60] or "web",
            device=device_name(user_agent, client=client),
            expires_at=now + dt.timedelta(days=ttl_days),
        )
    )
    await db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at < now)
    )
    return token


async def resolve_session(
    db: AsyncSession, token: str, *, ttl_days: int
) -> tuple[AppUser, Tenant, uuid.UUID] | None:
    row = (
        await db.execute(
            select(UserSession, AppUser, Tenant)
            .join(AppUser, AppUser.id == UserSession.user_id)
            .join(Tenant, Tenant.id == AppUser.tenant_id)
            .where(UserSession.token_hash == hash_token(token))
        )
    ).one_or_none()
    if row is None:
        return None
    session, user, tenant = row
    now = utcnow()
    if session.expires_at <= now or not user.is_active:
        return None
    if now - session.last_seen_at > _TOUCH_EVERY:
        session.last_seen_at = now
        session.expires_at = now + dt.timedelta(days=ttl_days)
        await db.commit()
    return user, tenant, session.id


async def issue_invitation(db: AsyncSession, user: AppUser) -> str:
    """Una persona tiene como mucho una invitación vigente."""
    token = new_token()
    await db.execute(delete(Invitation).where(Invitation.user_id == user.id))
    db.add(
        Invitation(
            user_id=user.id, token_hash=hash_token(token), expires_at=utcnow() + INVITATION_TTL
        )
    )
    return token
