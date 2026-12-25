"""Carga semanal de cada persona sobre el plan previsto."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass

from app.intelligence.health.engine import ProjectData
from app.intelligence.schedule.calendar import WorkCalendar
from app.intelligence.schedule.network import HOURS_PER_DAY, Network, dedication
from app.intelligence.schedule.planner import ScheduleResult
from app.schemas.domain import ResourceRow

# A partir de aquí una semana cuenta como sobrecargada. Un día de más por semana se
# absorbe; más que eso no se sostiene.
OVERLOAD_PCT = 110.0


@dataclass(frozen=True, slots=True)
class WeekLoad:
    start: dt.date
    hours: float
    # Horas disponibles tras restar festivos, ausencias y dedicación parcial.
    capacity: float

    @property
    def load_pct(self) -> float | None:
        return round(100 * self.hours / self.capacity, 1) if self.capacity > 0 else None


@dataclass(frozen=True, slots=True)
class PersonLoad:
    name: str
    role: str | None
    allocation_pct: float | None
    key_resource: bool
    # False si aparece como responsable de tareas pero no en el equipo.
    in_team: bool
    open_tasks: int
    remaining_hours: float
    weeks: tuple[WeekLoad, ...]
    absences: tuple[tuple[dt.date, dt.date], ...]

    @property
    def peak_pct(self) -> float | None:
        return max((w.load_pct for w in self.weeks if w.load_pct is not None), default=None)

    @property
    def overloaded_weeks(self) -> int:
        return sum((w.load_pct or 0) > OVERLOAD_PCT for w in self.weeks)


def is_absent(person: ResourceRow | None, day: dt.date) -> bool:
    if person is None:
        return False
    if person.available_from and day < person.available_from:
        return True
    if person.available_to and day > person.available_to:
        return True
    return any(start <= day <= end for start, end in person.absences)


def compute_workload(
    data: ProjectData,
    network: Network,
    schedule: ScheduleResult,
    *,
    calendar: WorkCalendar,
    weeks: int = 10,
) -> tuple[PersonLoad, ...]:
    team = {r.resource: r for r in data.resources}
    monday = data.as_of - dt.timedelta(days=data.as_of.weekday())
    starts = [monday + dt.timedelta(weeks=i) for i in range(weeks)]
    horizon = [
        day
        for i in range(weeks * 7)
        if (day := monday + dt.timedelta(days=i)) >= data.as_of and calendar.is_workday(day)
    ]

    hours: dict[str, dict[dt.date, float]] = defaultdict(lambda: defaultdict(float))
    remaining: dict[str, float] = defaultdict(float)
    count: dict[str, int] = defaultdict(int)
    planned = {t.key: t for t in schedule.tasks}
    for node in network.open_nodes:
        owner = node.row.owner
        if owner is None or node.row.milestone:
            continue
        task = planned[node.key]
        person = team.get(owner)
        estimated = node.row.estimated_hours
        # Sin horas estimadas se supone que la tarea ocupa toda su dedicación.
        pending = (
            estimated * (1 - node.progress)
            if estimated
            else node.remaining * HOURS_PER_DAY * dedication(person)
        )
        count[owner] += 1
        remaining[owner] += pending
        first = max(task.resume, data.as_of)
        days = []
        day = first
        while day <= task.finish:
            if calendar.is_workday(day) and not is_absent(person, day):
                days.append(day)
            day += dt.timedelta(days=1)
        for day in days or [first]:
            week = day - dt.timedelta(days=day.weekday())
            hours[owner][week] += pending / len(days or [first])

    people = []
    for name in sorted({*team, *count}):
        person = team.get(name)
        share = dedication(person)
        capacity: dict[dt.date, float] = defaultdict(float)
        for day in horizon:
            if not is_absent(person, day):
                capacity[day - dt.timedelta(days=day.weekday())] += HOURS_PER_DAY * share
        people.append(
            PersonLoad(
                name=name,
                role=person.role if person else None,
                allocation_pct=person.allocation_pct if person else None,
                key_resource=person.key_resource if person else False,
                in_team=person is not None,
                open_tasks=count[name],
                remaining_hours=round(remaining[name], 1),
                weeks=tuple(
                    WeekLoad(start, round(hours[name][start], 1), round(capacity[start], 1))
                    for start in starts
                ),
                absences=person.absences if person else (),
            )
        )
    return tuple(people)
