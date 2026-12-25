"""Acceso: primera cuenta, inicio de sesión, demostración e invitaciones."""

from __future__ import annotations

import datetime as dt
import secrets
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response
from pydantic import EmailStr, Field, StringConstraints
from sqlalchemy import delete, func, select

from app.api.v1.common import ApiModel, Input, Message
from app.auth.deps import CurrentUser, Principal
from app.auth.passwords import MIN_LENGTH, hash_password, needs_rehash, verify_password
from app.auth.sessions import (
    COOKIE_NAME,
    DEVICE_CODE_TTL,
    hash_token,
    issue_device_code,
    open_session,
    take_key,
)
from app.brand import APP_NAME, APP_VERSION
from app.context import AppContext, Ctx, Db
from app.dev.demo.reports import add_reports
from app.dev.demo.seed import create_demo
from app.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError, UnauthorizedError
from app.models import AppUser, Invitation, KeyPurpose, Tenant, UserRole, UserSession, utcnow
from app.services import audit
from app.services.dashboards import starter_dashboards
from app.services.workspace import WorkspaceSettings

router = APIRouter(tags=["acceso"])

ClientKind = Literal["web", "native"]
Password = Annotated[str, StringConstraints(min_length=MIN_LENGTH, max_length=200)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]


class AppConfigOut(ApiModel):
    app_name: str
    version: str
    # Con qué se entra: cuentas propias o las de Microsoft de la organización.
    auth: Literal["local", "entra"]
    needs_setup: bool
    needs_setup_code: bool
    demo_enabled: bool
    # Motor de IA en uso. "local" significa que nada sale de este servidor.
    ai_engine: str
    ai_is_external: bool


class WorkspaceOut(ApiModel):
    id: uuid.UUID
    name: str
    is_demo: bool
    currency: str
    tolerance_workdays: int
    holidays: list[dt.date]
    allow_sharing: bool

    @classmethod
    def of(cls, tenant: Tenant) -> WorkspaceOut:
        settings = WorkspaceSettings.of(tenant)
        return cls(
            id=tenant.id,
            name=tenant.name,
            is_demo=tenant.is_demo,
            currency=settings.currency,
            tolerance_workdays=settings.tolerance_workdays,
            holidays=list(settings.holidays),
            allow_sharing=settings.allow_sharing,
        )


class MeOut(ApiModel):
    id: uuid.UUID
    email: str
    name: str
    role: UserRole
    can_write: bool
    is_admin: bool
    # Falso con cuentas de Microsoft y en la demostración: no hay ninguna que cambiar.
    has_password: bool
    preferences: dict[str, str | bool | None]
    workspace: WorkspaceOut


class SessionOut(ApiModel):
    me: MeOut
    # Solo para apps nativas. El navegador usa una cookie que JavaScript no lee.
    token: str | None = None


class SetupIn(Input):
    workspace: Name
    name: Name
    email: EmailStr
    password: Password
    setup_code: str = Field(default="", max_length=40)
    client: ClientKind = "web"


class LoginIn(Input):
    email: EmailStr
    password: str = Field(max_length=200)
    client: ClientKind = "web"


class DemoIn(Input):
    client: ClientKind = "web"


class ProfileIn(Input):
    name: Name | None = None
    preferences: dict[str, str | bool | None] | None = Field(default=None, max_length=20)


class PasswordIn(Input):
    current: str = Field(max_length=200)
    new: Password


class InvitationOut(ApiModel):
    name: str
    email: str
    workspace: str


class AcceptInvitationIn(Input):
    token: str = Field(max_length=100)
    password: Password
    client: ClientKind = "web"


class DeviceCodeOut(ApiModel):
    code: str
    expires_at: dt.datetime


class DeviceCodeIn(Input):
    code: str = Field(max_length=40)
    client: ClientKind = "web"


class DeviceOut(ApiModel):
    id: uuid.UUID
    client: str
    # «Firefox en Windows», si el navegador lo dijo.
    device: str | None
    created_at: dt.datetime
    last_seen_at: dt.datetime
    is_current: bool


def me_out(user: AppUser, tenant: Tenant) -> MeOut:
    role = UserRole(user.role)
    return MeOut(
        id=user.id,
        email=user.email,
        name=user.name,
        role=role,
        can_write=role is not UserRole.VIEWER,
        is_admin=role is UserRole.ADMIN,
        has_password=user.password_hash is not None,
        preferences=user.preferences or {},
        workspace=WorkspaceOut.of(tenant),
    )


async def has_accounts(db: Db) -> bool:
    count = await db.scalar(
        select(func.count())
        .select_from(AppUser)
        .join(Tenant, Tenant.id == AppUser.tenant_id)
        .where(Tenant.is_demo.is_(False))
    )
    return bool(count)


def is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "")
    return request.url.scheme == "https" or forwarded.split(",")[0].strip() == "https"


async def start_session(
    context: AppContext,
    db: Db,
    request: Request,
    response: Response,
    user: AppUser,
    tenant: Tenant,
    client: ClientKind,
) -> SessionOut:
    # El espacio de demostración se borra al día siguiente: la cookie, también.
    ttl = 1 if tenant.is_demo else context.settings.session_days
    agent = request.headers.get("user-agent", "")
    token = await open_session(db, user, client=client, ttl_days=ttl, user_agent=agent)
    audit.record(db, tenant_id=tenant.id, user_id=user.id, action="session.opened", client=client)
    await db.commit()
    if client == "native":
        return SessionOut(me=me_out(user, tenant), token=token)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=ttl * 86400,
        httponly=True,
        samesite="lax",
        secure=is_https(request),
        path="/",
    )
    return SessionOut(me=me_out(user, tenant))


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def require_own_accounts(context: AppContext) -> None:
    """Con Entra ID no hay contraseñas: ni se crean, ni se cambian, ni sirven para entrar."""
    if context.settings.uses_entra:
        raise ForbiddenError("Aquí se entra con la cuenta de Microsoft.", code="entra")


def forbid_in_demo(principal: Principal) -> None:
    if principal.tenant.is_demo:
        raise ForbiddenError(
            "En la demostración no se pueden gestionar cuentas. Crea tu propio espacio.",
            code="demo",
        )


@router.get("/config")
async def read_config(context: Ctx, db: Db) -> AppConfigOut:
    settings = context.settings
    needs_setup = not await has_accounts(db)
    return AppConfigOut(
        app_name=APP_NAME,
        version=APP_VERSION,
        auth=settings.effective_auth_provider,
        needs_setup=needs_setup,
        needs_setup_code=needs_setup and context.setup_code is not None,
        demo_enabled=settings.is_demo_enabled,
        ai_engine=settings.llm_provider if settings.uses_language_model else "local",
        ai_is_external=settings.uses_language_model,
    )


async def check_setup(context: AppContext, db: Db, request: Request, code: str) -> None:
    """Solo se puede empezar una vez, y fuera de local solo quien ve el registro."""
    context.login_limiter.check(f"setup:{client_ip(request)}")
    if await has_accounts(db):
        raise ConflictError("Esta instalación ya tiene cuentas. Pide una invitación.")
    if context.setup_code is not None and not secrets.compare_digest(
        context.setup_code.encode(), code.encode()
    ):
        raise ForbiddenError("El código de instalación no es correcto. Está en el registro.")


async def create_workspace(db: Db, name: str, user: AppUser) -> tuple[Tenant, AppUser]:
    """El espacio de trabajo y quien lo administra."""
    tenant = Tenant(name=name, settings=WorkspaceSettings().dump())
    db.add(tenant)
    await db.flush()
    user.tenant_id, user.role = tenant.id, UserRole.ADMIN
    db.add(user)
    await db.flush()
    db.add_all(starter_dashboards(tenant, user.id))
    return tenant, user


@router.post("/auth/setup", status_code=201)
async def setup(
    body: SetupIn, context: Ctx, db: Db, request: Request, response: Response
) -> SessionOut:
    """Crea el espacio de trabajo y su primera cuenta. Solo funciona una vez."""
    require_own_accounts(context)
    await check_setup(context, db, request, body.setup_code)
    tenant, user = await create_workspace(
        db,
        body.workspace,
        AppUser(
            email=body.email.lower(),
            name=body.name,
            password_hash=hash_password(body.password),
        ),
    )
    return await start_session(context, db, request, response, user, tenant, body.client)


@router.post("/auth/login")
async def login(
    body: LoginIn, context: Ctx, db: Db, request: Request, response: Response
) -> SessionOut:
    require_own_accounts(context)
    email, origin = body.email.lower(), f"ip:{client_ip(request)}"
    context.login_limiter.check(f"mail:{email}", origin)
    row = (
        await db.execute(
            select(AppUser, Tenant)
            .join(Tenant, Tenant.id == AppUser.tenant_id)
            .where(AppUser.email == email, Tenant.is_demo.is_(False))
        )
    ).one_or_none()
    user, tenant = row if row is not None else (None, None)
    is_valid = verify_password(body.password, user.password_hash if user else None)
    if user is None or tenant is None or not is_valid or not user.is_active:
        raise UnauthorizedError("El correo o la contraseña no son correctos.")
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    context.login_limiter.clear(f"mail:{email}")
    context.login_limiter.forgive(origin)
    return await start_session(context, db, request, response, user, tenant, body.client)


@router.post("/auth/demo", status_code=201)
async def start_demo(
    body: DemoIn, context: Ctx, db: Db, request: Request, response: Response
) -> SessionOut:
    """Abre una copia propia de la cartera de ejemplo. No exige cuenta."""
    if not context.settings.is_demo_enabled:
        raise ForbiddenError("Esta instalación no ofrece demostración.", code="demo_disabled")
    context.login_limiter.check(f"demo:{client_ip(request)}")
    tenant, visitor = await create_demo(context, db)
    session = await start_session(context, db, request, response, visitor, tenant, body.client)
    await add_reports(context, Principal(visitor, tenant, uuid.uuid4()))
    return session


@router.post("/auth/logout")
async def logout(principal: CurrentUser, db: Db, response: Response) -> Message:
    await db.execute(delete(UserSession).where(UserSession.id == principal.session_id))
    await db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    return Message(detail="Sesión cerrada.")


@router.get("/auth/me")
async def read_me(principal: CurrentUser) -> MeOut:
    return me_out(principal.user, principal.tenant)


@router.patch("/auth/me")
async def update_me(body: ProfileIn, principal: CurrentUser, db: Db) -> MeOut:
    if body.name is not None and not principal.tenant.is_demo:
        principal.user.name = body.name
    if body.preferences is not None:
        principal.user.preferences = {**(principal.user.preferences or {}), **body.preferences}
    await db.commit()
    return me_out(principal.user, principal.tenant)


@router.post("/auth/password")
async def change_password(
    body: PasswordIn, principal: CurrentUser, context: Ctx, db: Db
) -> Message:
    require_own_accounts(context)
    forbid_in_demo(principal)
    context.login_limiter.check(f"password:{principal.user.id}")
    if not verify_password(body.current, principal.user.password_hash):
        raise InvalidError("La contraseña actual no es correcta.")
    principal.user.password_hash = hash_password(body.new)
    # Quien tuviera una sesión abierta con la contraseña anterior, sale.
    await db.execute(
        delete(UserSession).where(
            UserSession.user_id == principal.user.id, UserSession.id != principal.session_id
        )
    )
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="password.changed",
    )
    await db.commit()
    return Message(detail="Contraseña cambiada. Se han cerrado tus otras sesiones.")


@router.get("/auth/sessions")
async def list_sessions(principal: CurrentUser, db: Db) -> list[DeviceOut]:
    if principal.tenant.is_demo:
        # La cuenta de demostración es compartida: no se enseñan otras visitas.
        return []
    rows = await db.scalars(
        select(UserSession)
        .where(UserSession.user_id == principal.user.id, UserSession.expires_at > utcnow())
        .order_by(UserSession.last_seen_at.desc())
    )
    return [
        DeviceOut(
            id=s.id,
            client=s.client,
            device=s.device,
            created_at=s.created_at,
            last_seen_at=s.last_seen_at,
            is_current=s.id == principal.session_id,
        )
        for s in rows
    ]


@router.delete("/auth/sessions/{session_id}")
async def close_session(session_id: uuid.UUID, principal: CurrentUser, db: Db) -> Message:
    forbid_in_demo(principal)
    await db.execute(
        delete(UserSession).where(
            UserSession.id == session_id, UserSession.user_id == principal.user.id
        )
    )
    await db.commit()
    return Message(detail="Sesión cerrada.")


@router.post("/auth/device-code", status_code=201)
async def create_device_code(principal: CurrentUser, db: Db) -> DeviceCodeOut:
    """Código de un solo uso para entrar con esta misma cuenta en otro dispositivo."""
    code = await issue_device_code(db, principal.user)
    await db.commit()
    return DeviceCodeOut(code=code, expires_at=utcnow() + DEVICE_CODE_TTL)


@router.post("/auth/device-code/redeem")
async def redeem_device_code(
    body: DeviceCodeIn, context: Ctx, db: Db, request: Request, response: Response
) -> SessionOut:
    origin = f"device-code:{client_ip(request)}"
    context.login_limiter.check(origin)
    key = await take_key(db, KeyPurpose.DEVICE, body.code)
    row = (
        await db.execute(
            select(AppUser, Tenant)
            .join(Tenant, Tenant.id == AppUser.tenant_id)
            .where(AppUser.id == key.user_id, AppUser.is_active.is_(True))
        )
        if key is not None
        else None
    )
    found = row.one_or_none() if row is not None else None
    if found is None:
        raise UnauthorizedError("El código no es correcto o ha caducado. Crea otro.")
    context.login_limiter.forgive(origin)
    user, tenant = found
    return await start_session(context, db, request, response, user, tenant, body.client)


async def find_invitation(db: Db, token: str) -> tuple[Invitation, AppUser, Tenant]:
    row = (
        await db.execute(
            select(Invitation, AppUser, Tenant)
            .join(AppUser, AppUser.id == Invitation.user_id)
            .join(Tenant, Tenant.id == AppUser.tenant_id)
            .where(Invitation.token_hash == hash_token(token), Invitation.expires_at > utcnow())
        )
    ).one_or_none()
    if row is None or not row[1].is_active:
        raise NotFoundError("La invitación no es válida o ha caducado. Pide una nueva.")
    invitation, user, tenant = row
    return invitation, user, tenant


@router.get("/auth/invitations/{token}")
async def read_invitation(token: str, context: Ctx, db: Db, request: Request) -> InvitationOut:
    context.login_limiter.check(f"invitation:{client_ip(request)}")
    _, user, tenant = await find_invitation(db, token)
    return InvitationOut(name=user.name, email=user.email, workspace=tenant.name)


@router.post("/auth/invitations/accept")
async def accept_invitation(
    body: AcceptInvitationIn, context: Ctx, db: Db, request: Request, response: Response
) -> SessionOut:
    require_own_accounts(context)
    context.login_limiter.check(f"invitation:{client_ip(request)}")
    invitation, user, tenant = await find_invitation(db, body.token)
    user.password_hash = hash_password(body.password)
    await db.delete(invitation)
    # Una invitación nueva a quien ya tenía cuenta sirve para recuperarla.
    await db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    return await start_session(context, db, request, response, user, tenant, body.client)
