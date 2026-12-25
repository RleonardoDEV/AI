"""Conversación entre personas: comentarios, avisos y accesos que alguien concede."""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin, utcnow


class CommentTarget(StrEnum):
    PROJECT = "project"
    TASK = "task"
    RISK = "risk"
    REGISTER = "register"
    REPORT = "report"


class Comment(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "comment"
    __table_args__ = (Index("ix_comment_project_target", "project_id", "target", "key"),)

    # Vacío solo en un informe de cartera.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE")
    )
    report_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("report.id", ondelete="CASCADE"), index=True
    )
    target: Mapped[str] = mapped_column(String(12))
    # Código del elemento, no su identificador: al reimportar un Excel las filas se
    # crean de nuevo con el mismo código y la conversación no se pierde.
    key: Mapped[str] = mapped_column(String(40), default="")
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("app_user.id", ondelete="SET NULL")
    )
    text: Mapped[str] = mapped_column(Text)
    # Identificadores de las personas mencionadas.
    mentions: Mapped[list[Any]] = mapped_column(default=list)
    edited_at: Mapped[dt.datetime | None]


class NoticeKind(StrEnum):
    MENTION = "mention"
    COMMENT = "comment"
    ASSIGNED = "assigned"
    # Lo que esperaba una tarea propia ha terminado: ya puede empezar.
    READY = "ready"
    # Un reajuste ha cambiado las fechas de tareas propias.
    PLAN = "plan"
    ALERT = "alert"
    ACCESS = "access"
    ROUTINE = "routine"


class Notification(IdMixin, TenantMixin, Base):
    """Aviso en la bandeja de una persona."""

    __tablename__ = "notification"
    __table_args__ = (Index("ix_notification_user_created", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(12))
    title: Mapped[str] = mapped_column(String(240))
    body: Mapped[str] = mapped_column(String(400), default="")
    # Ruta de la aplicación donde se ve aquello de lo que avisa.
    link: Mapped[str] = mapped_column(String(300))
    # Quien lo provoca. Vacío = el sistema.
    actor: Mapped[str | None] = mapped_column(String(120))
    is_priority: Mapped[bool] = mapped_column(default=False)
    # Avisos seguidos sobre lo mismo se juntan en uno mientras no se lean.
    group_key: Mapped[str] = mapped_column(String(120), default="")
    count: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    read_at: Mapped[dt.datetime | None]
    archived_at: Mapped[dt.datetime | None]
    snoozed_until: Mapped[dt.datetime | None]


class TokenKind(StrEnum):
    # Lectura desde un asistente externo (MCP).
    MCP = "mcp"
    # Calendario al que se suscribe otra aplicación.
    CALENDAR = "calendar"


class PersonalToken(IdMixin, TenantMixin, Base):
    """Clave de solo lectura con la que otra aplicación actúa como esta persona."""

    __tablename__ = "personal_token"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # Últimos caracteres, para reconocerla en la lista.
    hint: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    last_used_at: Mapped[dt.datetime | None]
    expires_at: Mapped[dt.datetime | None]


class ReportShare(IdMixin, TenantMixin, Base):
    """Enlace de lectura a un informe para quien no tiene cuenta."""

    __tablename__ = "report_share"

    report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("report.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # Código adicional que se da por otra vía. Vacío = basta el enlace.
    code_hash: Mapped[str | None] = mapped_column(String(255))
    # Si a esta persona se le retira el acceso, el enlace deja de funcionar.
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[dt.datetime]
    views: Mapped[int] = mapped_column(default=0)
    last_viewed_at: Mapped[dt.datetime | None]
