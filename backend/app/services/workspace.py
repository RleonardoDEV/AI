"""Ajustes del espacio de trabajo que afectan a los cálculos."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from app.intelligence.schedule.calendar import WorkCalendar
from app.models import Tenant

DEFAULT_TOLERANCE = 5


@dataclass(frozen=True, slots=True)
class WorkspaceSettings:
    currency: str = "EUR"
    # Días laborables de margen antes de considerar que hay retraso.
    tolerance_workdays: int = DEFAULT_TOLERANCE
    holidays: tuple[dt.date, ...] = ()

    @classmethod
    def of(cls, tenant: Tenant) -> WorkspaceSettings:
        raw = tenant.settings or {}
        return cls(
            currency=str(raw.get("currency") or "EUR"),
            tolerance_workdays=int(raw.get("tolerance_workdays") or DEFAULT_TOLERANCE),
            holidays=tuple(sorted(dt.date.fromisoformat(d) for d in raw.get("holidays") or ())),
        )

    def dump(self) -> dict[str, Any]:
        return {
            "currency": self.currency,
            "tolerance_workdays": self.tolerance_workdays,
            "holidays": [d.isoformat() for d in self.holidays],
        }

    def calendar(self) -> WorkCalendar:
        return WorkCalendar(frozenset(self.holidays))
