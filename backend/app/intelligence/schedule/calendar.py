"""Calendario laboral y eje de tiempo en días laborables.

Todo el cálculo de plazos se hace sobre un eje continuo donde cada unidad es un
día laborable. Una tarea que ocupa los días 3 y 4 empieza en t=3 y acaba en t=5,
que es exactamente cuando puede empezar la siguiente.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]

# Fracción de día por debajo de la cual una diferencia es redondeo y no trabajo.
ROUNDING = 1e-6


def whole_days(time: float) -> int:
    """Días completos que hacen falta para llegar a `time`."""
    return int(np.ceil(time - ROUNDING))


def _d64(day: dt.date) -> np.datetime64:
    return np.datetime64(day, "D")


@dataclass(frozen=True)
class WorkCalendar:
    """Lunes a viernes salvo los festivos indicados (docs/08 §D)."""

    holidays: frozenset[dt.date] = frozenset()
    _busdays: Any = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        calendar = np.busdaycalendar(
            weekmask="1111100", holidays=[_d64(h) for h in sorted(self.holidays)]
        )
        object.__setattr__(self, "_busdays", calendar)

    def is_workday(self, day: dt.date) -> bool:
        return bool(np.is_busday(_d64(day), busdaycal=self._busdays))

    def on_or_after(self, day: dt.date) -> dt.date:
        return self.shift(day, 0)

    def shift(self, day: dt.date, workdays: int) -> dt.date:
        """El día laborable situado `workdays` después de `day`."""
        moved = np.busday_offset(_d64(day), workdays, roll="forward", busdaycal=self._busdays)
        return moved.astype(dt.date)  # type: ignore[no-any-return]

    def count(self, start: dt.date, end: dt.date) -> int:
        """Días laborables entre dos fechas, ambas inclusive."""
        if end < start:
            return 0
        after = _d64(end + dt.timedelta(days=1))
        return int(np.busday_count(_d64(start), after, busdaycal=self._busdays))

    def grid(self, origin: dt.date) -> TimeGrid:
        return TimeGrid(self, self.on_or_after(origin))


@dataclass(frozen=True)
class TimeGrid:
    """Conversión entre fechas y posiciones del eje de días laborables."""

    calendar: WorkCalendar
    origin: dt.date

    def start_time(self, day: dt.date) -> float:
        """Comienzo del primer día laborable en `day` o después."""
        # Antes del origen NumPy cuenta un festivo hacia atrás: sábado sería viernes, no lunes.
        day = self.calendar.on_or_after(day)
        return float(
            np.busday_count(_d64(self.origin), _d64(day), busdaycal=self.calendar._busdays)
        )

    def finish_time(self, day: dt.date) -> float:
        """Final del último día laborable en `day` o antes."""
        return self.start_time(day + dt.timedelta(days=1))

    def days(self, first: int, count: int) -> list[dt.date]:
        """`count` días laborables seguidos desde la posición `first`."""
        positions = np.arange(first, first + count)
        moved = np.busday_offset(
            _d64(self.origin), positions, roll="forward", busdaycal=self.calendar._busdays
        )
        return list(moved.astype(object))

    def start_date(self, time: float) -> dt.date:
        return self.calendar.shift(self.origin, int(np.floor(time + ROUNDING)))

    def finish_date(self, time: float) -> dt.date:
        return self.calendar.shift(self.origin, whole_days(time) - 1)
