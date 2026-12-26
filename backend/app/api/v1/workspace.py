"""Ajustes del espacio, personas y registro de actividad."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import EmailStr, Field, StringConstraints
from sqlalchemy import delete, select

from app.api.v1.auth import Name, WorkspaceOut, forbid_in_demo
from app.api.v1.common import ApiModel, Input
from app.auth.deps import Admin, CurrentUser
from app.auth.sessions import INVITATION_TTL, issue_invitation
from app.context import Ctx, Db
from app.errors import ConflictError, InvalidError, NotFoundError
from app.models import AppUser, AuditLog, Project, UserRole, UserSession, utcnow
from app.services import audit
from app.services.events import Event
from app.services.workspace import WorkspaceSettings, has_other_admin

router = APIRouter(tags=["espacio"])

Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class WorkspaceIn(Input):
    name: Name | None = None
    currency: Currency | None = None
    tolerance_workdays: int | None = Field(default=None, ge=1, le=60)
    holidays: list[dt.date] | None = Field(default=None, max_length=400)
    allow_sharing: bool | None = None


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    name: str
    role: UserRole
    is_active: bool
    # Todavía no ha aceptado la invitación.
    is_pending: bool
    last_login_at: dt.datetime | None

    @classmethod
    def of(cls, user: AppUser) -> UserOut:
        return cls(
            id=user.id,
            email=user.email,
            name=user.name,
            role=UserRole(user.role),
            is_active=user.is_active,
            is_pending=user.password_hash is None and user.external_id is None,
            last_login_at=user.last_login_at,
        )


class SignInOut(ApiModel):
    """Cómo se entra, para quien administra."""

    provider: Literal["local", "entra"]
    # Último día que vale el certificado con el que este servidor se identifica en Microsoft.
    # Vacío si no usa certificado.
    certificate_expires: dt.date | None


class PersonOut(ApiModel):
    """Lo mínimo para compartir un proyecto con alguien del espacio."""

    id: uuid.UUID
    name: str
    email: str


class UserIn(Input):
    email: EmailStr
    name: Name
    role: UserRole = UserRole.MEMBER


class UserPatch(Input):
    name: Name | None = None
    role: UserRole | None = None
    is_active: bool | None = None


class InvitedOut(ApiModel):
    user: UserOut
    # Se enseña una sola vez: en la base solo queda su hash.
    token: str
    expires_at: dt.datetime


class ActivityOut(ApiModel):
    id: uuid.UUID
    at: dt.datetime
    user: str
    action: str
    project_id: uuid.UUID | None
    project: str | None
    detail: dict[str, Any]


@router.patch("/workspace")
async def update_workspace(
    body: WorkspaceIn, principal: Admin, context: Ctx, db: Db
) -> WorkspaceOut:
    tenant = principal.tenant
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if name := changes.pop("name", None):
        tenant.name = name
    if changes:
        current = WorkspaceSettings.of(tenant).dump()
        if "holidays" in changes:
            changes["holidays"] = sorted({d.isoformat() for d in changes["holidays"]})
        tenant.settings = {**(tenant.settings or {}), **current, **changes}
    audit.record(
        db,
        tenant_id=tenant.id,
        user_id=principal.user.id,
        action="workspace.updated",
        fields=sorted(body.model_fields_set),
    )
    await db.commit()
    context.events.publish(tenant.id, Event("workspace"))
    return WorkspaceOut.of(tenant)


@router.get("/workspace/sign-in")
async def sign_in_state(_: Admin, context: Ctx) -> SignInOut:
    return SignInOut(
        provider=context.settings.effective_auth_provider,
        certificate_expires=context.entra.certificate_expires if context.entra else None,
    )


@router.get("/people")
async def list_people(principal: CurrentUser, db: Db) -> list[PersonOut]:
    users = await db.scalars(
        select(AppUser)
        .where(AppUser.tenant_id == principal.tenant.id, AppUser.is_active.is_(True))
        .order_by(AppUser.name)
    )
    return [PersonOut.model_validate(u) for u in users]


@router.get("/users")
async def list_users(principal: Admin, db: Db) -> list[UserOut]:
    users = await db.scalars(
        select(AppUser).where(AppUser.tenant_id == principal.tenant.id).order_by(AppUser.name)
    )
    return [UserOut.of(u) for u in users]


@router.post("/users", status_code=201)
async def invite_user(body: UserIn, principal: Admin, db: Db) -> InvitedOut:
    forbid_in_demo(principal)
    email = body.email.lower()
    if await db.scalar(select(AppUser.id).where(AppUser.email == email)):
        raise ConflictError("Ya hay una cuenta con ese correo.")
    user = AppUser(tenant_id=principal.tenant.id, email=email, name=body.name, role=body.role)
    db.add(user)
    await db.flush()
    token = await issue_invitation(db, user)
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="user.invited",
        target=str(user.id),
        role=body.role.value,
    )
    await db.commit()
    return InvitedOut(user=UserOut.of(user), token=token, expires_at=utcnow() + INVITATION_TTL)


async def _find_user(db: Db, principal: Admin, user_id: uuid.UUID) -> AppUser:
    user = await db.scalar(
        select(AppUser).where(AppUser.id == user_id, AppUser.tenant_id == principal.tenant.id)
    )
    if user is None:
        raise NotFoundError("Esta persona no existe.")
    return user


async def _forbid_last_admin(db: Db, user: AppUser) -> None:
    if not await has_other_admin(db, user):
        raise InvalidError("Tiene que quedar al menos un administrador activo.")


@router.patch("/users/{user_id}")
async def update_user(user_id: uuid.UUID, body: UserPatch, principal: Admin, db: Db) -> UserOut:
    forbid_in_demo(principal)
    user = await _find_user(db, principal, user_id)
    loses_admin = body.role not in (None, UserRole.ADMIN) or body.is_active is False
    if user.role == UserRole.ADMIN and user.is_active and loses_admin:
        await _forbid_last_admin(db, user)
    if body.name is not None:
        user.name = body.name
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            await db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="user.updated",
        target=str(user.id),
        fields=sorted(body.model_fields_set),
    )
    await db.commit()
    return UserOut.of(user)


@router.post("/users/{user_id}/invitation")
async def renew_invitation(user_id: uuid.UUID, principal: Admin, db: Db) -> InvitedOut:
    """Nuevo enlace. Sirve también para que alguien recupere su contraseña."""
    forbid_in_demo(principal)
    user = await _find_user(db, principal, user_id)
    if not user.is_active:
        raise InvalidError("La cuenta está desactivada. Reactívala primero.")
    token = await issue_invitation(db, user)
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="user.invited",
        target=str(user.id),
    )
    await db.commit()
    return InvitedOut(user=UserOut.of(user), token=token, expires_at=utcnow() + INVITATION_TTL)


@router.get("/activity")
async def list_activity(
    principal: Admin, db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[ActivityOut]:
    rows = await db.execute(
        select(AuditLog, AppUser.name, Project.name)
        .outerjoin(AppUser, AppUser.id == AuditLog.user_id)
        .outerjoin(Project, Project.id == AuditLog.project_id)
        .where(AuditLog.tenant_id == principal.tenant.id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return [
        ActivityOut(
            id=log.id,
            at=log.created_at,
            user=user or "Sistema",
            action=log.action,
            project_id=log.project_id if project else None,
            project=project,
            detail=log.detail,
        )
        for log, user, project in rows
    ]
