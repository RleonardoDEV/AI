"""Ajustes del espacio de trabajo que afectan a los cálculos."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.intelligence.schedule.calendar import WorkCalendar
from app.models import AppUser, Tenant, UserRole

DEFAULT_TOLERANCE = 5


@dataclass(frozen=True, slots=True)
class WorkspaceSettings:
    currency: str = "EUR"
    # Días laborables de margen antes de considerar que hay retraso.
    tolerance_workdays: int = DEFAULT_TOLERANCE
    holidays: tuple[dt.date, ...] = ()
    # Si se apaga, los enlaces públicos ya creados también dejan de abrirse.
    allow_sharing: bool = True

    @classmethod
    def of(cls, tenant: Tenant) -> WorkspaceSettings:
        raw = tenant.settings or {}
        return cls(
            currency=str(raw.get("currency") or "EUR"),
            tolerance_workdays=int(raw.get("tolerance_workdays") or DEFAULT_TOLERANCE),
            holidays=tuple(sorted(dt.date.fromisoformat(d) for d in raw.get("holidays") or ())),
            allow_sharing=bool(raw.get("allow_sharing", True)),
        )

    def dump(self) -> dict[str, Any]:
        return {
            "currency": self.currency,
            "tolerance_workdays": self.tolerance_workdays,
            "holidays": [d.isoformat() for d in self.holidays],
            "allow_sharing": self.allow_sharing,
        }

    def calendar(self) -> WorkCalendar:
        return WorkCalendar(frozenset(self.holidays))


async def has_other_admin(db: AsyncSession, user: AppUser) -> bool:
    """Si alguien más, con la cuenta activa, administra el espacio."""
    others = await db.scalar(
        select(func.count()).where(
            AppUser.tenant_id == user.tenant_id,
            AppUser.id != user.id,
            AppUser.role == UserRole.ADMIN,
            AppUser.is_active.is_(True),
        )
    )
    return bool(others)
