"""Espacio de trabajo, personas, sesiones y auditoría."""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin, utcnow


class UserRole(StrEnum):
    # Gestiona personas, ajustes y todos los proyectos del espacio.
    ADMIN = "ADMIN"
    # Crea proyectos y trabaja en los que tiene asignados.
    MEMBER = "MEMBER"
    # Solo lectura de los proyectos asignados.
    VIEWER = "VIEWER"


class ProjectRole(StrEnum):
    OWNER = "OWNER"
    EDITOR = "EDITOR"
    VIEWER = "VIEWER"


class Tenant(IdMixin, TimestampMixin, Base):
    __tablename__ = "tenant"

    name: Mapped[str] = mapped_column(String(120))
    # Todo lo que cuelga de un espacio de demostración es sintético (docs/05 §3.5).
    is_demo: Mapped[bool] = mapped_column(default=False)
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)


class AppUser(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "app_user"

    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(16), default=UserRole.MEMBER)
    # Vacío hasta que la persona acepta la invitación o si entra con Entra ID.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    # `oid` de Entra ID cuando el acceso es corporativo.
    external_id: Mapped[str | None] = mapped_column(String(64), index=True, unique=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    preferences: Mapped[dict[str, Any]] = mapped_column(default=dict)
    last_login_at: Mapped[dt.datetime | None]


class UserSession(IdMixin, Base):
    """Sesión revocable. Solo se guarda el hash del token, nunca el token."""

    __tablename__ = "user_session"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    client: Mapped[str] = mapped_column(String(60), default="web")
    # «Firefox en Windows»: para reconocerla en la lista de sesiones abiertas.
    device: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[dt.datetime]


class Invitation(IdMixin, Base):
    __tablename__ = "invitation"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[dt.datetime]


class KeyPurpose(StrEnum):
    # El viaje de ida y vuelta a Microsoft para iniciar sesión.
    ENTRA = "ENTRA"
    # El código con el que alguien que ya está dentro entra en otro dispositivo.
    DEVICE = "DEVICE"


class OneTimeKey(IdMixin, Base):
    """Llave que se usa una vez y caduca en minutos. Solo se guarda su hash."""

    __tablename__ = "one_time_key"

    purpose: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    expires_at: Mapped[dt.datetime]


class ProjectAccess(TenantMixin, Base):
    __tablename__ = "project_access"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), default=ProjectRole.EDITOR)


class AuditLog(IdMixin, TenantMixin, Base):
    """Quién hizo qué. Nunca guarda contenido de documentos ni preguntas."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_tenant_created", "tenant_id", "created_at"),)

    user_id: Mapped[uuid.UUID | None]
    action: Mapped[str] = mapped_column(String(60))
    project_id: Mapped[uuid.UUID | None]
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
