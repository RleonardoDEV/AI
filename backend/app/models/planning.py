"""Referencias contra las que se mide un plan: líneas base, objetivos y rutinas."""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import Date, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin, utcnow


class Baseline(IdMixin, TenantMixin, Base):
    """Copia inmutable del plan en una fecha, para saber qué ha cambiado desde entonces."""

    __tablename__ = "baseline"
    __table_args__ = (
        Index(
            "uq_baseline_reference",
            "project_id",
            unique=True,
            sqlite_where=text("is_reference"),
            postgresql_where=text("is_reference"),
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    taken_on: Mapped[dt.date] = mapped_column(Date)
    # La guarda el sistema antes de reajustar un plan, para poder volver atrás.
    is_automatic: Mapped[bool] = mapped_column(default=False)
    # Contra ella se mide si el proyecto va al día. Como mucho una por proyecto.
    is_reference: Mapped[bool] = mapped_column(default=False)
    # {"target_end", "tasks": [{key, title, phase, owner, start, end, hours, days, milestone}],
    #  "budget": {categoría: importe planificado}}
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_by: Mapped[uuid.UUID | None]
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class Goal(IdMixin, TenantMixin, TimestampMixin, Base):
    """Objetivo con resultados clave que se calculan solos a partir de los proyectos."""

    __tablename__ = "goal"

    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("app_user.id", ondelete="SET NULL")
    )
    starts_on: Mapped[dt.date] = mapped_column(Date)
    ends_on: Mapped[dt.date] = mapped_column(Date)
    created_by: Mapped[uuid.UUID | None]
    # Proyectos con los que se calcula; vacío = toda la cartera, también la que venga.
    # Quien no los ve todos no ve el objetivo.
    scope: Mapped[list[Any]] = mapped_column(default=list)
    # Lista de `KeyResult`, en el orden en que se enseñan.
    results: Mapped[list[Any]] = mapped_column(default=list)
    closed_at: Mapped[dt.datetime | None]
    version: Mapped[int] = mapped_column(default=1)

    __mapper_args__ = {"version_id_col": version}


class RunStatus(StrEnum):
    DONE = "done"
    # Se comprobó y no había nada que hacer.
    IDLE = "idle"
    FAILED = "failed"


class Routine(IdMixin, TenantMixin, TimestampMixin, Base):
    """Trabajo que se repite solo: por calendario o cuando se cumple una condición.

    Actúa con los permisos de quien la crea, comprobados cada vez.
    """

    __tablename__ = "routine"

    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    # Vacío = todos los proyectos que ve su dueño.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE")
    )
    trigger: Mapped[dict[str, Any]] = mapped_column(default=dict)
    action: Mapped[dict[str, Any]] = mapped_column(default=dict)
    is_enabled: Mapped[bool] = mapped_column(default=True)
    # De lo que ya se ha avisado, para no repetirlo mientras siga igual.
    seen: Mapped[list[Any]] = mapped_column(default=list)
    next_run_at: Mapped[dt.datetime | None] = mapped_column(index=True)
    last_run_at: Mapped[dt.datetime | None]


class RoutineRun(IdMixin, TenantMixin, Base):
    __tablename__ = "routine_run"

    routine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("routine.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(8))
    # Qué pasó, en una frase que se puede leer meses después.
    summary: Mapped[str] = mapped_column(String(400))
    link: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
