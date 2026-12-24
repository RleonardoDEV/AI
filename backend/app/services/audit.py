"""Registro de auditoría: quién hizo qué, sin contenido (docs/04 §4)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


def record(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID | None,
    action: str,
    project_id: uuid.UUID | None = None,
    **detail: Any,
) -> None:
    """Se confirma con la transacción en curso: sin acción no hay registro."""
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            action=action,
            project_id=project_id,
            detail=detail,
        )
    )
