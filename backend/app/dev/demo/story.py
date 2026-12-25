"""Guion de un proyecto ficticio y su estado en cualquier fecha.

Un guion describe el plan y cómo se fue ejecutando. A partir de él se obtiene la
foto de cualquier día, y con eso el histórico semanal sale del mismo motor que
usa la aplicación: ninguna tendencia de la demostración está pintada a mano.

Todos los desplazamientos son días naturales respecto a hoy (negativo = pasado).
"""

from __future__ import annotations

import datetime as dt
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.intelligence.schedule.calendar import WorkCalendar
from app.schemas.domain import (
    Level,
    RegisterKind,
    RegisterStatus,
    RiskStatus,
    TaskStatus,
)

_CALENDAR = WorkCalendar()
_FAR = dt.date(2200, 1, 1)


@dataclass(frozen=True, slots=True)
class Block:
    reason: str
    since: int
    until: int | None = None


@dataclass(frozen=True, slots=True)
class Job:
    key: str
    title: str
    phase: str
    owner: str | None
    days: int
    hours: float
    after: tuple[str, ...] = ()
    critical: bool = False
    milestone: bool = False
    priority: Level | None = None
    # Ritmo propio. Sin valor, el del proyecto.
    pace: float | None = None
    block: Block | None = None
    # Espera en días laborables tras sus predecesoras.
    lag: int = 0
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class Hazard:
    description: str
    category: str
    probability: Level
    impact: Level
    owner: str | None
    raised: int
    mitigation: str | None = None
    # Desde cuándo se está mitigando y desde cuándo está cerrado.
    mitigating: int | None = None
    closed: int | None = None
    due: int | None = None


@dataclass(frozen=True, slots=True)
class Entry:
    kind: RegisterKind
    title: str
    raised: int
    owner: str | None = None
    severity: Level | None = None
    due: int | None = None
    closed: int | None = None
    outcome: RegisterStatus = RegisterStatus.RESOLVED
    impact_days: float | None = None
    impact_cost: float | None = None
    reopened: int = 0
    from_customer: bool = False
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class Member:
    name: str
    role: str
    allocation: float
    key: bool = False
    # (desde, hasta, motivo)
    absences: tuple[tuple[int, int, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Revision:
    """Cambio del plan posterior a su línea base."""

    key: str
    # Día en el que se cambió.
    on: int
    # Horas que tenía antes. Sin valor, las mismas.
    hours: float | None = None
    # Días laborables que se ha retrasado desde entonces.
    moved: int = 0
    # No estaba en el plan inicial.
    is_new: bool = False


@dataclass(frozen=True)
class Story:
    code: str
    name: str
    client: str
    category: str
    description: str
    manager: str
    start: int
    # Margen entre el último hito planificado y la fecha comprometida.
    buffer: int
    # Duración real frente a la prevista: >1 es ir más lento.
    pace: float
    # Euros gastados por euro de trabajo completado: <1 es gastar de más.
    cost_performance: float
    budget: float
    jobs: tuple[Job, ...]
    team: tuple[Member, ...]
    hazards: tuple[Hazard, ...] = ()
    entries: tuple[Entry, ...] = ()
    # Reparto del presupuesto por categoría.
    split: dict[str, float] = field(default_factory=lambda: {"Personal": 1.0})
    tracks_register: bool = True
    # Qué ha cambiado desde el plan inicial. None = no se guardó ninguna línea base.
    revisions: tuple[Revision, ...] | None = ()


@dataclass(frozen=True, slots=True)
class _Run:
    """Fechas planificadas y reales de una tarea, en días laborables."""

    planned_start: dt.date
    planned_end: dt.date
    actual_start: dt.date
    actual_end: dt.date
    # Horas que consumió (o consumirá) en total.
    hours: float


class Timeline:
    """Ejecuta el guion una vez y responde por el estado en cualquier día."""

    def __init__(self, story: Story, today: dt.date) -> None:
        self.story = story
        self.today = today
        self.start = _CALENDAR.on_or_after(self._day(story.start))
        self._noise = random.Random(story.code)  # noqa: S311 - datos de ejemplo
        self.runs: dict[str, _Run] = {}
        for job in story.jobs:
            self.runs[job.key] = self._execute(job)
        self.revisions = {r.key: r for r in story.revisions or ()}
        last = max(r.planned_end for r in self.runs.values())
        self.target_end = _CALENDAR.on_or_after(last + dt.timedelta(days=story.buffer))

    def _day(self, offset: int) -> dt.date:
        return self.today + dt.timedelta(days=offset)

    def _pace(self, job: Job, planned_start: dt.date) -> float:
        """Los retrasos no están desde el primer día: se van acumulando."""
        pace = job.pace or self.story.pace
        if job.pace is not None or pace <= 1:
            return pace
        elapsed = (planned_start - self.start).days / max(1, (self.today - self.start).days)
        return 0.93 + (pace - 0.93) * min(1.5, 2 * elapsed)

    def _execute(self, job: Job) -> _Run:
        previous = [self.runs[k] for k in job.after]
        shift = 1 + job.lag
        planned_start = max(
            (_CALENDAR.shift(p.planned_end, shift) for p in previous), default=self.start
        )
        actual_start = max(
            (_CALENDAR.shift(p.actual_end, shift) for p in previous), default=self.start
        )
        if job.milestone:
            planned = max((p.planned_end for p in previous), default=self.start)
            reached = max((p.actual_end for p in previous), default=self.start)
            return _Run(planned, planned, reached, reached, 0)

        pace = self._pace(job, planned_start) * self._noise.uniform(0.9, 1.1)
        duration = max(1, round(job.days * pace))
        actual_end = _CALENDAR.shift(actual_start, duration - 1)
        if job.block is not None:
            since = max(self._day(job.block.since), actual_start)
            if since <= actual_end:
                resume = self._day(job.block.until) if job.block.until is not None else _FAR
                waited = _CALENDAR.count(since, resume - dt.timedelta(days=1))
                actual_end = _CALENDAR.shift(actual_end, min(waited, 400))
        return _Run(
            planned_start=planned_start,
            planned_end=_CALENDAR.shift(planned_start, job.days - 1),
            actual_start=actual_start,
            actual_end=actual_end,
            hours=job.hours * pace,
        )

    def _blocked_days(self, job: Job, day: dt.date) -> int:
        if job.block is None:
            return 0
        since = max(self._day(job.block.since), self.runs[job.key].actual_start)
        end = self._day(job.block.until) if job.block.until is not None else _FAR
        last = min(day, end - dt.timedelta(days=1))
        return _CALENDAR.count(since, last)

    def _fraction(self, job: Job, day: dt.date) -> float:
        """Parte hecha de una tarea al cierre de un día."""
        run = self.runs[job.key]
        if day >= run.actual_end:
            return 1.0
        if day < run.actual_start or job.milestone:
            return 0.0
        total = _CALENDAR.count(run.actual_start, run.actual_end)
        if job.block is not None:
            total -= self._blocked_days(job, run.actual_end)
        worked = _CALENDAR.count(run.actual_start, day) - self._blocked_days(job, day)
        return min(0.95, max(0.0, worked / max(1, total)))

    def earned(self, day: dt.date) -> float:
        """Fracción del trabajo total completada."""
        total = sum(j.hours for j in self.story.jobs)
        return sum(j.hours * self._fraction(j, day) for j in self.story.jobs) / total

    def planned(self, day: dt.date) -> float:
        total = sum(j.hours for j in self.story.jobs)
        done = 0.0
        for job in self.story.jobs:
            run = self.runs[job.key]
            if job.milestone or day < run.planned_start:
                continue
            length = _CALENDAR.count(run.planned_start, run.planned_end)
            elapsed = _CALENDAR.count(run.planned_start, min(day, run.planned_end))
            done += job.hours * elapsed / max(1, length)
        return done / total

    # ── Fotos ───────────────────────────────────────────────────────────────
    def _pending(self, key: str, day: dt.date) -> Revision | None:
        """El cambio del plan que ese día todavía no se había hecho."""
        revision = self.revisions.get(key)
        return revision if revision and day < self._day(revision.on) else None

    def tasks(self, day: dt.date) -> list[dict[str, Any]]:
        rows = []
        missing = {j.key for j in self.story.jobs if (r := self._pending(j.key, day)) and r.is_new}
        for position, job in enumerate(self.story.jobs, start=1):
            if job.key in missing:
                continue
            run, revision = self.runs[job.key], self._pending(job.key, day)
            back = -revision.moved if revision else 0
            hours = revision.hours if revision and revision.hours else job.hours
            fraction = self._fraction(job, day)
            # Se declara a ojo, de cinco en cinco, como en cualquier proyecto.
            progress = 5.0 * round(20 * fraction)
            is_blocked = (
                job.block is not None
                and fraction < 1
                and self._blocked_days(job, day) > 0
                and (job.block.until is None or day < self._day(job.block.until))
            )
            has_started = day >= run.actual_start and not job.milestone
            if fraction >= 1:
                status = TaskStatus.DONE
            elif is_blocked:
                status = TaskStatus.BLOCKED
            else:
                status = TaskStatus.IN_PROGRESS if has_started else TaskStatus.NOT_STARTED
            since = None
            if is_blocked and job.block is not None:
                since = max(self._day(job.block.since), run.actual_start)
            is_open = status in (TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED)
            rows.append(
                {
                    "key": job.key,
                    "title": job.title,
                    "description": job.detail,
                    "phase": job.phase,
                    "owner": job.owner,
                    "status": status,
                    "priority": job.priority or (Level.HIGH if job.critical else Level.MEDIUM),
                    "planned_start": _CALENDAR.shift(run.planned_start, back),
                    "planned_end": _CALENDAR.shift(run.planned_end, back),
                    "actual_start": run.actual_start if fraction >= 1 or is_open else None,
                    "actual_end": run.actual_end if fraction >= 1 else None,
                    "progress_pct": 100.0 if fraction >= 1 else progress if is_open else None,
                    "estimated_hours": None if job.milestone else hours,
                    "actual_hours": (
                        round(run.hours * fraction) if fraction > 0 and not job.milestone else None
                    ),
                    "milestone": job.milestone,
                    "critical": job.critical,
                    "blocked_since": since,
                    "blocked_reason": job.block.reason if is_blocked and job.block else None,
                    "depends_on": [k for k in job.after if k not in missing],
                    "position": float(position),
                }
            )
        return rows

    def initial_budget(self) -> list[dict[str, Any]]:
        """El presupuesto de partida: sin los cambios que se aprobaron después."""
        approved = sum(
            e.impact_cost or 0
            for e in self.story.entries
            if e.kind is RegisterKind.CHANGE
            and e.closed is not None
            and e.outcome is RegisterStatus.RESOLVED
        )
        share = 1 - approved / self.story.budget if self.story.budget else 1
        return [
            {**row, "planned_amount": round(row["planned_amount"] * share, -1)}
            for row in self.budget(self.start)
        ]

    def risks(self, day: dt.date) -> list[dict[str, Any]]:
        rows = []
        for number, hazard in enumerate(self.story.hazards, start=1):
            if day < self._day(hazard.raised):
                continue
            status = RiskStatus.OPEN
            if hazard.mitigating is not None and day >= self._day(hazard.mitigating):
                status = RiskStatus.MITIGATING
            if hazard.closed is not None and day >= self._day(hazard.closed):
                status = RiskStatus.CLOSED
            rows.append(
                {
                    "key": f"R-{number}",
                    "description": hazard.description,
                    "category": hazard.category,
                    "probability": hazard.probability,
                    "impact": hazard.impact,
                    "owner": hazard.owner,
                    "status": status,
                    "mitigation": hazard.mitigation,
                    "identified_on": self._day(hazard.raised),
                    "due_date": self._day(hazard.due) if hazard.due is not None else None,
                }
            )
        return rows

    def register(self, day: dt.date) -> list[dict[str, Any]]:
        rows = []
        counters: dict[RegisterKind, int] = {}
        for entry in self.story.entries:
            counters[entry.kind] = counters.get(entry.kind, 0) + 1
            if day < self._day(entry.raised):
                continue
            is_closed = entry.closed is not None and day >= self._day(entry.closed)
            closed_on = self._day(entry.closed) if is_closed and entry.closed is not None else None
            rows.append(
                {
                    "key": f"{entry.kind[0]}-{counters[entry.kind]}",
                    "kind": entry.kind,
                    "title": entry.title,
                    "detail": entry.detail,
                    "status": entry.outcome if is_closed else RegisterStatus.OPEN,
                    "severity": entry.severity,
                    "owner": entry.owner,
                    "raised_on": self._day(entry.raised),
                    "due_date": self._day(entry.due) if entry.due is not None else None,
                    "closed_on": closed_on,
                    "impact_days": entry.impact_days,
                    "impact_cost": entry.impact_cost,
                    "reopened": entry.reopened if is_closed or entry.reopened else 0,
                    "from_customer": entry.from_customer,
                }
            )
        return rows

    def team(self) -> list[dict[str, Any]]:
        return [
            {
                "name": m.name,
                "role": m.role,
                "allocation_pct": m.allocation,
                "available_from": None,
                "available_to": None,
                "absence_days": None,
                "key_resource": m.key,
                "absences": [
                    {
                        "from": self._day(a).isoformat(),
                        "to": self._day(b).isoformat(),
                        "reason": reason,
                    }
                    for a, b, reason in m.absences
                ],
            }
            for m in self.story.team
        ]

    def budget(self, day: dt.date) -> list[dict[str, Any]]:
        """Gasto mensual por categoría, coherente con el trabajo hecho."""
        if self.story.budget <= 0:
            return []
        months = []
        cursor = self.start.replace(day=1)
        while cursor <= self.target_end:
            following = (cursor + dt.timedelta(days=32)).replace(day=1)
            months.append((cursor, following - dt.timedelta(days=1)))
            cursor = following
        rows = []
        for category, share in self.story.split.items():
            amount = self.story.budget * share
            for first, last in months:
                before = first - dt.timedelta(days=1)
                planned = amount * (self.planned(last) - self.planned(before))
                actual = None
                if first <= day:
                    until = min(last, day)
                    done = self.earned(until) - self.earned(before)
                    actual = amount * done / self.story.cost_performance
                if planned < 1 and not actual:
                    continue
                rows.append(
                    {
                        "item": f"{category} · {first:%m/%Y}",
                        "category": category,
                        "period": f"{first:%Y-%m}",
                        "planned_amount": float(math.floor(planned / 10) * 10),
                        "actual_amount": (
                            None if actual is None else float(math.floor(actual / 10) * 10)
                        ),
                        "planned_hours": None,
                        "actual_hours": None,
                        "currency": "EUR",
                    }
                )
        return rows


def split_keys(text: str) -> tuple[str, ...]:
    return tuple(text.split())


def jobs(*rows: Sequence[Any] | Job) -> tuple[Job, ...]:
    """Notación breve: clave, título, fase, responsable, días, horas, predecesoras."""
    result = []
    for row in rows:
        if isinstance(row, Job):
            result.append(row)
            continue
        key, title, phase, owner, days, hours, after, *extra = row
        options = extra[0] if extra else {}
        result.append(Job(key, title, phase, owner, days, hours, split_keys(after), **options))
    return tuple(result)


def milestone(key: str, title: str, phase: str, after: str, *, critical: bool = True) -> Job:
    return Job(key, title, phase, None, 0, 0, split_keys(after), critical=critical, milestone=True)
