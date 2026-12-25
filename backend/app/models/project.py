"""Datos de proyecto: plan, riesgos, registro, equipo y presupuesto."""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import Date, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin
from app.schemas.domain import RegisterStatus, RiskStatus, TaskStatus


def new_revision() -> str:
    return uuid.uuid4().hex


class ProjectStatus(StrEnum):
    PLANNING = "PLANNING"
    ACTIVE = "ACTIVE"
    ON_HOLD = "ON_HOLD"
    CLOSED = "CLOSED"


class Project(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "project"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    code: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(160))
    client: Mapped[str | None] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(Text)
    manager: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default=ProjectStatus.ACTIVE)
    start_date: Mapped[dt.date | None] = mapped_column(Date)
    # Fecha comprometida. El retraso siempre se mide contra ella.
    target_end: Mapped[dt.date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    is_synthetic: Mapped[bool] = mapped_column(default=False)
    # El proyecto lleva registro de incidencias, cambios y decisiones. Sin él,
    # un registro vacío significa "no se mide", no "todo va bien".
    tracks_register: Mapped[bool] = mapped_column(default=True)
    # Fuentes de Excel con demasiadas filas en cuarentena: su Health es UNKNOWN.
    unreliable_sources: Mapped[list[Any]] = mapped_column(default=list)
    # Origen de cada bloque de datos, para citar la fuente real.
    sources: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Cambia con cada escritura en el proyecto o en sus datos. Es la clave de la
    # caché de análisis: aleatoria para que dos escrituras simultáneas nunca
    # produzcan el mismo valor.
    revision: Mapped[str] = mapped_column(String(32), default=new_revision)
    archived_at: Mapped[dt.datetime | None]


class _ProjectChild(IdMixin, TenantMixin, TimestampMixin):
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )


class Task(_ProjectChild, Base):
    __tablename__ = "task"
    __table_args__ = (UniqueConstraint("project_id", "key"),)

    key: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(240))
    description: Mapped[str | None] = mapped_column(Text)
    phase: Mapped[str | None] = mapped_column(String(80))
    owner: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default=TaskStatus.NOT_STARTED)
    priority: Mapped[str | None] = mapped_column(String(8))
    planned_start: Mapped[dt.date | None] = mapped_column(Date)
    planned_end: Mapped[dt.date | None] = mapped_column(Date)
    actual_start: Mapped[dt.date | None] = mapped_column(Date)
    actual_end: Mapped[dt.date | None] = mapped_column(Date)
    progress_pct: Mapped[float | None]
    estimated_hours: Mapped[float | None]
    actual_hours: Mapped[float | None]
    milestone: Mapped[bool] = mapped_column(default=False)
    critical: Mapped[bool] = mapped_column(default=False)
    blocked_since: Mapped[dt.date | None] = mapped_column(Date)
    blocked_reason: Mapped[str | None] = mapped_column(String(240))
    # Días de trabajo efectivo. Lo guarda el reajuste, porque la ventana que propone
    # puede incluir ausencias. Cambiar las fechas a mano lo borra.
    effort_days: Mapped[float | None]
    # Claves de otras tareas del mismo proyecto. Puede contener referencias que
    # no existen (llegan así en Excel): el planificador las reporta.
    depends_on: Mapped[list[Any]] = mapped_column(default=list)
    # [{"text": "...", "done": false}]: pasos que no merecen ser una tarea.
    checklist: Mapped[list[Any]] = mapped_column(default=list)
    position: Mapped[float] = mapped_column(default=0.0)


class Risk(_ProjectChild, Base):
    __tablename__ = "risk"
    __table_args__ = (UniqueConstraint("project_id", "key"),)

    key: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(80))
    probability: Mapped[str | None] = mapped_column(String(8))
    impact: Mapped[str | None] = mapped_column(String(8))
    owner: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default=RiskStatus.OPEN)
    mitigation: Mapped[str | None] = mapped_column(Text)
    identified_on: Mapped[dt.date | None] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date)


class RegisterItem(_ProjectChild, Base):
    """Incidencias, cambios de alcance y decisiones."""

    __tablename__ = "register_item"
    __table_args__ = (UniqueConstraint("project_id", "key"),)

    key: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(12), index=True)
    title: Mapped[str] = mapped_column(String(240))
    detail: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default=RegisterStatus.OPEN)
    severity: Mapped[str | None] = mapped_column(String(8))
    owner: Mapped[str | None] = mapped_column(String(120))
    raised_on: Mapped[dt.date | None] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    closed_on: Mapped[dt.date | None] = mapped_column(Date)
    impact_days: Mapped[float | None]
    impact_cost: Mapped[float | None]
    reopened: Mapped[int] = mapped_column(default=0)
    from_customer: Mapped[bool] = mapped_column(default=False)


class Resource(_ProjectChild, Base):
    __tablename__ = "resource"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str | None] = mapped_column(String(80))
    allocation_pct: Mapped[float | None]
    available_from: Mapped[dt.date | None] = mapped_column(Date)
    available_to: Mapped[dt.date | None] = mapped_column(Date)
    absence_days: Mapped[float | None]
    key_resource: Mapped[bool] = mapped_column(default=False)
    # [{"from": "2026-01-05", "to": "2026-01-09", "reason": "Vacaciones"}]
    absences: Mapped[list[Any]] = mapped_column(default=list)


class BudgetEntry(_ProjectChild, Base):
    __tablename__ = "budget_entry"

    item: Mapped[str] = mapped_column(String(160))
    category: Mapped[str | None] = mapped_column(String(80))
    period: Mapped[str | None] = mapped_column(String(20))
    planned_amount: Mapped[float | None]
    actual_amount: Mapped[float | None]
    planned_hours: Mapped[float | None]
    actual_hours: Mapped[float | None]
    currency: Mapped[str | None] = mapped_column(String(3))


class IngestionRun(_ProjectChild, Base):
    """Trazabilidad de cada importación, con sus filas en cuarentena."""

    __tablename__ = "ingestion_run"

    source: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(240))
    content_hash: Mapped[str] = mapped_column(String(64))
    valid_rows: Mapped[int]
    quarantined_rows: Mapped[int]
    report: Mapped[dict[str, Any]] = mapped_column(default=dict)
    user_id: Mapped[uuid.UUID | None]
