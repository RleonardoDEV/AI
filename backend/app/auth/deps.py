"""Identidad de quien llama, resuelta en cada petición."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.auth.sessions import CLIENT_HEADER, COOKIE_NAME, resolve_session
from app.context import Ctx, Db
from app.errors import ForbiddenError, UnauthorizedError
from app.models import AppUser, Tenant, UserRole

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True, slots=True)
class Principal:
    user: AppUser
    tenant: Tenant
    session_id: uuid.UUID

    @property
    def is_admin(self) -> bool:
        return self.user.role == UserRole.ADMIN

    @property
    def can_write(self) -> bool:
        return self.user.role in (UserRole.ADMIN, UserRole.MEMBER)


def _read_token(request: Request) -> tuple[str | None, bool]:
    """(token, ¿viene de la cookie?). Las apps nativas usan la cabecera."""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip(), False
    return request.cookies.get(COOKIE_NAME), True


async def get_principal(request: Request, context: Ctx, db: Db) -> Principal:
    token, from_cookie = _read_token(request)
    if not token:
        raise UnauthorizedError("Inicia sesión para continuar.")
    if from_cookie and request.method not in _SAFE_METHODS and CLIENT_HEADER not in request.headers:
        raise ForbiddenError("Petición rechazada: no procede de la aplicación.", code="csrf")
    settings = context.settings
    # Con Entra ID no se alarga: cada pocos días hay que volver a pasar por Microsoft.
    extend_days = None if settings.uses_entra else settings.session_days
    resolved = await resolve_session(db, token, extend_days=extend_days)
    if resolved is None:
        raise UnauthorizedError("Tu sesión ha caducado. Vuelve a entrar.")
    user, tenant, session_id = resolved
    return Principal(user=user, tenant=tenant, session_id=session_id)


CurrentUser = Annotated[Principal, Depends(get_principal)]


async def get_writer(principal: CurrentUser) -> Principal:
    if not principal.can_write:
        raise ForbiddenError("Tu cuenta es de solo lectura.")
    return principal


async def get_admin(principal: CurrentUser) -> Principal:
    if not principal.is_admin:
        raise ForbiddenError("Solo un administrador puede hacer esto.")
    return principal


Writer = Annotated[Principal, Depends(get_writer)]
Admin = Annotated[Principal, Depends(get_admin)]
