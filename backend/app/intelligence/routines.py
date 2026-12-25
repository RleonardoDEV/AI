"""Cuándo toca una rutina y qué cumple su condición. Sin base de datos ni reloj propio."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Literal
from zoneinfo import ZoneInfo

from app import formatting as fmt
from app import labels
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.grading import plural
from app.intelligence.kpi.catalog import Kpi, kpi_value
from app.intelligence.schedule.calendar import WorkCalendar
from app.schemas.domain import HealthStatus, RegisterKind, TaskStatus
from app.schemas.routines import (
    Action,
    CalendarTrigger,
    HealthTrigger,
    ItemTrigger,
    KpiTrigger,
    NotifyAction,
    ReportAction,
    TaskAction,
    Trigger,
)

WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


# ── Cuándo ──────────────────────────────────────────────────────────────────
def _is_its_day(trigger: CalendarTrigger, day: dt.date, calendar: WorkCalendar) -> bool:
    match trigger.every:
        case "day":
            return calendar.is_workday(day)
        case "week":
            return day.weekday() == trigger.weekday
        case "month" if trigger.day:
            return day.day == trigger.day
        case _:
            following = calendar.shift(day, 1) if calendar.is_workday(day) else day
            return following.month != day.month


def next_moment(
    trigger: CalendarTrigger, after: dt.datetime, zone: ZoneInfo, calendar: WorkCalendar
) -> dt.datetime:
    """El siguiente momento posterior a `after`, a la hora local aunque cambie el horario."""
    hour, minute = (int(part) for part in trigger.at.split(":"))
    day = after.astimezone(zone).date()
    for ahead in range(400):
        candidate = day + dt.timedelta(days=ahead)
        if not _is_its_day(trigger, candidate, calendar):
            continue
        moment = dt.datetime.combine(candidate, dt.time(hour, minute), zone)
        if moment > after:
            return moment.astimezone(dt.UTC)
    raise AssertionError("Un calendario siempre tiene un día siguiente")


# ── Qué cumple la condición ─────────────────────────────────────────────────
Target = Literal["task", "register", "project"]


@dataclass(frozen=True, slots=True)
class Match:
    """Algo que cumple la condición, en un proyecto."""

    # Lo identifica mientras siga igual: no se avisa dos veces de lo mismo.
    identity: str
    target: Target
    key: str
    title: str
    # «lleva 9 días bloqueada»
    detail: str
    owner: str | None = None


def _items(trigger: ItemTrigger, analysis: ProjectAnalysis) -> Iterator[Match]:
    today = analysis.data.as_of
    if trigger.kind == "undecided":
        for entry in analysis.data.register or ():
            late = (today - entry.due_date).days if entry.due_date else None
            is_late = late is not None and late >= max(1, trigger.days)
            if entry.kind is RegisterKind.DECISION and entry.is_open and is_late:
                yield Match(
                    identity=f"undecided:{entry.item_id}:{entry.due_date}",
                    target="register",
                    key=entry.item_id,
                    title=entry.title,
                    detail=f"debía estar tomada hace {plural(late or 0, 'día', 'días')}",
                    owner=entry.owner,
                )
        return
    for task in analysis.data.tasks:
        since = task.blocked_since if trigger.kind == "blocked" else task.planned_end
        if not task.is_open or since is None:
            continue
        days = (today - since).days
        if trigger.kind == "blocked":
            if task.status is not TaskStatus.BLOCKED or days < trigger.days:
                continue
            detail = f"lleva {plural(days, 'día', 'días')} bloqueada"
        elif trigger.kind == "overdue":
            if days < max(1, trigger.days):
                continue
            detail = f"venció hace {plural(days, 'día', 'días')}"
        else:
            if not 0 <= -days <= trigger.days:
                continue
            detail = "vence hoy" if days == 0 else f"vence el {fmt.day_month(since)}"
        yield Match(
            identity=f"{trigger.kind}:{task.task_id}:{since}",
            target="task",
            key=task.task_id,
            title=task.task,
            detail=detail,
            owner=task.owner,
        )


def find_matches(
    trigger: ItemTrigger | HealthTrigger | KpiTrigger,
    analysis: ProjectAnalysis,
    kpis: Mapping[str, Kpi],
    currency: str,
) -> list[Match]:
    name = analysis.data.project_name
    match trigger:
        case ItemTrigger():
            return list(_items(trigger, analysis))
        case HealthTrigger():
            status = analysis.health.overall
            level = HealthStatus(trigger.level)
            if status is HealthStatus.UNKNOWN or status.rank < level.rank:
                return []
            text = f"está «{labels.HEALTH[status].lower()}»"
            return [Match(f"health:{trigger.level}", "project", "", name, text)]
        case KpiTrigger():
            kpi = kpis.get(trigger.kpi)
            value = kpi_value(kpi, analysis.metrics).value if kpi else None
            if kpi is None or value is None:
                return []
            crossed = value < trigger.value if trigger.op == "below" else value > trigger.value
            if not crossed:
                return []
            now, limit = (fmt.quantity(v, kpi.unit, currency) for v in (value, trigger.value))
            side = "por debajo de" if trigger.op == "below" else "por encima de"
            text = f"tiene {kpi.name} en {now}, {side} {limit}"
            return [Match(f"kpi:{kpi.key}:{trigger.op}", "project", "", name, text)]


# ── En palabras ─────────────────────────────────────────────────────────────
def _at(time: str) -> str:
    """«08:00» → «a las 8:00»; «01:30» → «a la 1:30»."""
    hour, minute = time.split(":")
    return f"a {'la' if int(hour) == 1 else 'las'} {int(hour)}:{minute}"


def describe_trigger(trigger: Trigger, kpis: Mapping[str, Kpi], currency: str = "EUR") -> str:
    match trigger:
        case CalendarTrigger(every="day"):
            return f"Cada día laborable {_at(trigger.at)}"
        case CalendarTrigger(every="week"):
            return f"Cada {WEEKDAYS[trigger.weekday]} {_at(trigger.at)}"
        case CalendarTrigger(day=0):
            return f"El último día laborable del mes {_at(trigger.at)}"
        case CalendarTrigger():
            return f"El día {trigger.day} de cada mes {_at(trigger.at)}"
        case ItemTrigger():
            days = plural(trigger.days, "día", "días")
            late = "vence" if trigger.days <= 1 else f"lleva {days} vencida"
            return {
                "blocked": f"Cuando una tarea lleva {days} o más bloqueada"
                if trigger.days
                else "Cuando se bloquea una tarea",
                "overdue": f"Cuando una tarea {late}",
                "due": f"Cuando a una tarea le quedan {days} o menos"
                if trigger.days
                else "El día en que vence una tarea",
                "undecided": f"Cuando una decisión {late} sin tomar"
                if trigger.days > 1
                else "Cuando vence una decisión sin tomar",
            }[trigger.kind]
        case HealthTrigger(level="RED"):
            return "Cuando un proyecto llega a «crítico»"
        case HealthTrigger():
            state = labels.HEALTH[HealthStatus(trigger.level)].lower()
            return f"Cuando un proyecto pasa a «{state}» o peor"
        case KpiTrigger():
            kpi = kpis.get(trigger.kpi)
            limit = fmt.quantity(trigger.value, kpi.unit if kpi else "number", currency)
            verb = "baja de" if trigger.op == "below" else "pasa de"
            return f"Cuando {kpi.name if kpi else trigger.kpi} {verb} {limit}"


_TO = {
    "me": "te avisa",
    "lead": "avisa a quien dirige el proyecto",
    "owner": "avisa a cada responsable",
    "team": "avisa a todo el equipo",
}


def describe_action(action: Action, templates: Mapping[str, str]) -> str:
    match action:
        case NotifyAction(message=None):
            return _TO[action.to]
        case NotifyAction():
            return f"{_TO[action.to]}: «{action.message}»"
        case ReportAction():
            name = templates.get(action.template, action.template)
            return f"crea el informe «{name}» y {_TO[action.to]}"
        case TaskAction():
            who = f" para {action.owner}" if action.owner else ""
            return f"crea la tarea «{action.title}»{who}"


def summary_of(trigger: ItemTrigger | HealthTrigger | KpiTrigger, matches: Iterable[Match]) -> str:
    """«3 tareas bloqueadas», para el título del aviso."""
    found = list(matches)
    if len(found) == 1:
        only = found[0]
        return f"{f'«{only.title}»' if only.target != 'project' else only.title} {only.detail}"
    match trigger:
        case ItemTrigger(kind="blocked"):
            return f"{len(found)} tareas bloqueadas"
        case ItemTrigger(kind="overdue"):
            return f"{len(found)} tareas vencidas"
        case ItemTrigger(kind="due"):
            return f"{len(found)} tareas a punto de vencer"
        case ItemTrigger():
            return f"{len(found)} decisiones sin tomar"
        case HealthTrigger():
            state = labels.HEALTH[HealthStatus(trigger.level)].lower()
            return f"{len(found)} proyectos están «{state}» o peor"
        case KpiTrigger():
            return f"{len(found)} proyectos han cruzado el límite"
