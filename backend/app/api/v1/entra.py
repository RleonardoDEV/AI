"""Entrar con la cuenta de Microsoft de la organización.

Tener cuenta en la organización no basta: hace falta una invitación, o que Entra ID le haya
dado a la persona uno de los roles de la aplicación. El correo no decide nada, porque cambia
de dueño y lo controla quien administra el directorio: lo que une a una persona con su cuenta
es su `oid`.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy import delete, select

from app.api.v1.auth import (
    Name,
    check_setup,
    client_ip,
    create_workspace,
    find_invitation,
    has_accounts,
    is_https,
    start_session,
)
from app.api.v1.common import ApiModel, Input
from app.auth.entra import EntraClient, EntraError, EntraIdentity, Reason
from app.auth.sessions import hash_token, new_token, take_key
from app.context import AppContext, Ctx, Db
from app.errors import ForbiddenError, UnavailableError
from app.models import (
    AppUser,
    Invitation,
    KeyPurpose,
    OneTimeKey,
    Tenant,
    UserRole,
    UserSession,
    utcnow,
)
from app.services import audit
from app.services.workspace import has_other_admin

router = APIRouter(prefix="/auth/entra", tags=["acceso"])

_PATH = "/api/v1/auth/entra"
# Ata el viaje al navegador que lo empezó: nadie puede acabarlo con el enlace de otro.
_COOKIE = "atalaya_signin"
_TTL = dt.timedelta(minutes=10)
# Solo una pantalla de aquí: «//otra.web» y «/\otra.web» llevan fuera.
_OWN_PATH = re.compile(r"/(?![/\\])[^\s\\]*")

Refusal = Reason | Literal["no_access", "invitation", "taken", "email"]


class _RefusedError(Exception):
    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason)
        self.reason: Refusal = reason


class EntraStartIn(Input):
    # Con el enlace de una invitación, para aceptarla con la cuenta de Microsoft.
    invitation: str = Field(default="", max_length=100)
    # Para empezar: el nombre del espacio de trabajo y, fuera de local, el código.
    workspace: Name | None = None
    setup_code: str = Field(default="", max_length=40)
    # Pantalla a la que se vuelve.
    next: str = Field(default="/", max_length=500)


class EntraStartOut(ApiModel):
    url: str


def _entra(context: AppContext) -> EntraClient:
    if context.entra is None:
        raise ForbiddenError("Esta instalación no usa cuentas de Microsoft.", code="local")
    return context.entra


@router.post("/start")
async def start_sign_in(
    body: EntraStartIn, context: Ctx, db: Db, request: Request, response: Response
) -> EntraStartOut:
    """Adónde hay que ir para identificarse. Se vuelve por `/callback`."""
    entra = _entra(context)
    context.entra_limiter.check(f"entra:{client_ip(request)}")
    data: dict[str, Any] = {"next": body.next if _OWN_PATH.fullmatch(body.next) else "/"}
    if body.invitation:
        invitation, _, _ = await find_invitation(db, body.invitation)
        data["invitation"] = invitation.token_hash
    elif body.workspace is not None:
        await check_setup(context, db, request, body.setup_code)
        data["workspace"] = body.workspace
    try:
        data["flow"] = await entra.begin(f"{context.settings.public_url}{_PATH}/callback")
    except EntraError as error:
        raise UnavailableError(
            "No hay conexión con Microsoft. Prueba dentro de un momento."
        ) from error
    key = new_token()
    db.add(
        OneTimeKey(
            purpose=KeyPurpose.ENTRA,
            key_hash=hash_token(key),
            data=data,
            expires_at=utcnow() + _TTL,
        )
    )
    await db.commit()
    response.set_cookie(
        _COOKIE,
        key,
        max_age=int(_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=is_https(request),
        path=_PATH,
    )
    return EntraStartOut(url=data["flow"]["auth_uri"])


@router.get("/callback", response_class=RedirectResponse, status_code=303)
async def finish_sign_in(context: Ctx, db: Db, request: Request) -> RedirectResponse:
    """Aquí devuelve Microsoft a la persona. Siempre acaba en una pantalla, también si falla."""
    entra = _entra(context)
    home = context.settings.public_url
    key = await take_key(db, KeyPurpose.ENTRA, request.cookies.get(_COOKIE, ""))
    if key is None:
        return RedirectResponse(f"{home}/?signin=expired", status_code=303)
    try:
        who = await entra.finish(key.data["flow"], dict(request.query_params))
        user, tenant = await _admit(context, db, who, key.data)
    except (EntraError, _RefusedError) as refused:
        await db.rollback()
        answer = RedirectResponse(f"{home}/?signin={refused.reason}", status_code=303)
        answer.delete_cookie(_COOKIE, path=_PATH)
        return answer
    answer = RedirectResponse(f"{home}{key.data['next']}", status_code=303)
    answer.delete_cookie(_COOKIE, path=_PATH)
    await start_session(context, db, request, answer, user, tenant, "web")
    return answer


async def _admit(
    context: AppContext, db: Db, who: EntraIdentity, data: dict[str, Any]
) -> tuple[AppUser, Tenant]:
    """La cuenta de aquí que corresponde a esa persona, si le corresponde alguna."""
    user = await db.scalar(select(AppUser).where(AppUser.external_id == who.oid))
    if invitation := data.get("invitation"):
        user = await _accept(db, who, user, invitation)
    elif user is None and (name := data.get("workspace")):
        # Mientras estaba en Microsoft puede haber empezado otra persona.
        if await has_accounts(db):
            raise _RefusedError("no_access")
        _, user = await create_workspace(
            db, name, AppUser(email=who.email or who.oid, name=who.name, external_id=who.oid)
        )
        context.setup_code = None
    elif user is None and who.role is not None:
        user = await _join(db, who, who.role)
    if user is None or not user.is_active:
        raise _RefusedError("no_access")
    # En el rol manda Entra ID, salvo para dejar el espacio sin nadie que lo administre.
    is_only_admin = user.role == UserRole.ADMIN and not await has_other_admin(db, user)
    if who.role is not None and not is_only_admin:
        user.role = who.role
    tenant = await db.get_one(Tenant, user.tenant_id)
    return user, tenant


async def _accept(db: Db, who: EntraIdentity, current: AppUser | None, token_hash: str) -> AppUser:
    row = (
        await db.execute(
            select(Invitation, AppUser)
            .join(AppUser, AppUser.id == Invitation.user_id)
            .where(Invitation.token_hash == token_hash, Invitation.expires_at > utcnow())
        )
    ).one_or_none()
    if row is None:
        raise _RefusedError("invitation")
    invitation, invited = row
    if current is not None and current.id != invited.id:
        raise _RefusedError("taken")
    invited.external_id, invited.password_hash = who.oid, None
    await db.delete(invitation)
    # Una invitación nueva a quien ya tenía cuenta sirve para recuperarla.
    await db.execute(delete(UserSession).where(UserSession.user_id == invited.id))
    audit.record(db, tenant_id=invited.tenant_id, user_id=invited.id, action="account.linked")
    account: AppUser = invited
    return account


async def _join(db: Db, who: EntraIdentity, role: UserRole) -> AppUser:
    """Entra por primera vez alguien a quien Entra ID ya le ha dado un rol."""
    tenant = await db.scalar(select(Tenant).where(Tenant.is_demo.is_(False)))
    if tenant is None:
        raise _RefusedError("no_access")
    email = who.email or who.oid
    if await db.scalar(select(AppUser.id).where(AppUser.email == email)):
        # Que el correo coincida no prueba que sea la misma persona.
        raise _RefusedError("email")
    user = AppUser(tenant_id=tenant.id, email=email, name=who.name, role=role, external_id=who.oid)
    db.add(user)
    await db.flush()
    audit.record(db, tenant_id=tenant.id, user_id=user.id, action="user.joined", role=role.value)
    return user
