"""Lo que el sistema calcula y lo que las personas construyen con ello."""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import Date, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin, utcnow


class AlertStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


class ProjectSnapshot(IdMixin, TenantMixin, Base):
    """Foto semanal inmutable (ADR-007). Una por proyecto y semana ISO."""

    __tablename__ = "project_snapshot"
    __table_args__ = (UniqueConstraint("project_id", "iso_week"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    iso_week: Mapped[str] = mapped_column(String(8))
    taken_on: Mapped[dt.date] = mapped_column(Date)
    metrics: Mapped[dict[str, Any]] = mapped_column(default=dict)
    health: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Versiones con las que se calculó: sin ellas, el histórico no se interpreta.
    versions: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class Alert(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "alert"
    __table_args__ = (
        UniqueConstraint("project_id", "rule_id", "iso_week"),
        Index("ix_alert_tenant_status", "tenant_id", "status"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    rule_id: Mapped[str] = mapped_column(String(60))
    iso_week: Mapped[str] = mapped_column(String(8))
    severity: Mapped[str] = mapped_column(String(12))
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default=AlertStatus.ACTIVE)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # [{"at": "...", "action": "emitted|acknowledged|escalated", "by": "..."}]
    history: Mapped[list[Any]] = mapped_column(default=list)


class AlertMute(IdMixin, TenantMixin, Base):
    """Regla silenciada en un proyecto, siempre con motivo y caducidad."""

    __tablename__ = "alert_mute"
    __table_args__ = (UniqueConstraint("project_id", "rule_id"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"))
    rule_id: Mapped[str] = mapped_column(String(60))
    reason: Mapped[str] = mapped_column(String(240))
    until: Mapped[dt.date] = mapped_column(Date)
    user_id: Mapped[uuid.UUID | None]
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class KpiDefinition(IdMixin, TenantMixin, TimestampMixin, Base):
    """KPI definido por el usuario con una fórmula sobre métricas base."""

    __tablename__ = "kpi_definition"
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)

    key: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="custom")
    formula: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(16), default="number")
    direction: Mapped[str] = mapped_column(String(8), default="up")
    target: Mapped[float | None]
    thresholds: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_by: Mapped[uuid.UUID | None]


class Dashboard(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "dashboard"

    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(String(240))
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    is_shared: Mapped[bool] = mapped_column(default=False)
    widgets: Mapped[list[Any]] = mapped_column(default=list)
    # La gestiona SQLAlchemy: dos ediciones a la vez no se pisan en silencio.
    version: Mapped[int] = mapped_column(default=1)

    __mapper_args__ = {"version_id_col": version}


class ReportStatus(StrEnum):
    DRAFT = "DRAFT"
    # Cerrado: ni textos ni datos cambian mientras no se reabra.
    FINAL = "FINAL"


class Report(IdMixin, TenantMixin, TimestampMixin, Base):
    """Informe con datos congelados: lo que se envió no cambia después."""

    __tablename__ = "report"

    title: Mapped[str] = mapped_column(String(200))
    template: Mapped[str] = mapped_column(String(40))
    # Vacío = informe de cartera. Los proyectos incluidos quedan en `scope`.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[list[Any]] = mapped_column(default=list)
    as_of: Mapped[dt.date] = mapped_column(Date)
    # Días de los que cuenta las novedades.
    days: Mapped[int] = mapped_column(default=7)
    status: Mapped[str] = mapped_column(String(12), default=ReportStatus.DRAFT)
    audience: Mapped[str] = mapped_column(String(120), default="")
    # Cada bloque lleva sus datos, su evidencia y la receta para recalcularlo.
    blocks: Mapped[list[Any]] = mapped_column(default=list)
    # Primera frase, para reconocerlo en la lista sin leerlo entero.
    excerpt: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[uuid.UUID | None]
    version: Mapped[int] = mapped_column(default=1)

    __mapper_args__ = {"version_id_col": version}


class Conversation(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "conversation"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(160))


class ChatMessage(IdMixin, TenantMixin, Base):
    __tablename__ = "chat_message"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversation.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class Document(IdMixin, TenantMixin, TimestampMixin, Base):
    """Documento de proyecto. El original no se guarda (docs/04 §4)."""

    __tablename__ = "document"
    __table_args__ = (UniqueConstraint("project_id", "content_hash"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(240))
    kind: Mapped[str] = mapped_column(String(12))
    content_hash: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    chunk_count: Mapped[int] = mapped_column(default=0)
    injection_flag: Mapped[bool] = mapped_column(default=False)
    uploaded_by: Mapped[uuid.UUID | None]


class DocumentChunk(IdMixin, TenantMixin, Base):
    __tablename__ = "document_chunk"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    ordinal: Mapped[int]
    # Página o encabezado: lo que hace que la cita sea comprobable.
    locator: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    injection_flag: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
