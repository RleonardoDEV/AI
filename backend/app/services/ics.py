"""Calendario suscribible (iCalendar, RFC 5545): hitos y vencimientos propios.

Otra aplicación lo relee cada cierto tiempo, así que una fecha que cambia en el plan
cambia también en el calendario de cada persona sin que nadie la copie.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app import formatting as fmt
from app.brand import APP_NAME
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.mywork import is_person
from app.models import Project, utcnow
from app.schemas.domain import RegisterKind

_LINE_BYTES = 75


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    uid: str
    day: dt.date
    title: str
    detail: str
    path: str


def _escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Parte las líneas largas a 75 octetos sin cortar un carácter por la mitad."""
    chunks: list[str] = []
    current, size = "", 0
    for char in line:
        width = len(char.encode())
        # Las líneas de continuación empiezan por un espacio, que también cuenta.
        if size + width > (_LINE_BYTES if not chunks else _LINE_BYTES - 1):
            chunks.append(current)
            current, size = "", 0
        current, size = current + char, size + width
    chunks.append(current)
    return "\r\n ".join(chunks)


def project_events(
    project: Project, analysis: ProjectAnalysis, person: str
) -> Iterable[CalendarEvent]:
    """Hitos abiertos del proyecto y lo que vence a nombre de esta persona."""
    base = f"/projects/{project.id}"

    def uid(key: str) -> str:
        return str(uuid.uuid5(project.id, key))

    for task in analysis.schedule.tasks:
        row = next(t for t in analysis.data.tasks if t.task_id == task.key)
        mine = is_person(row.owner, person)
        if not row.is_open or task.planned_end is None or not (task.milestone or mine):
            continue
        what = "Hito" if task.milestone else "Vence"
        detail = f"{project.name}. Previsto para el {fmt.long_date(task.finish)}."
        yield CalendarEvent(
            uid(f"task:{task.key}"),
            task.planned_end,
            f"{what}: {task.title} ({project.code})",
            detail,
            f"{base}/plan?item={task.key}",
        )
    for entry in analysis.data.register or ():
        if entry.is_open and entry.due_date and is_person(entry.owner, person):
            what = "Decidir" if entry.kind is RegisterKind.DECISION else "Resolver"
            yield CalendarEvent(
                uid(f"register:{entry.item_id}"),
                entry.due_date,
                f"{what}: {entry.title} ({project.code})",
                project.name,
                f"{base}/register?item={entry.item_id}",
            )
    for risk in analysis.data.risks:
        if risk.is_open and risk.due_date and is_person(risk.owner, person):
            yield CalendarEvent(
                uid(f"risk:{risk.risk_id}"),
                risk.due_date,
                f"Revisar riesgo: {risk.description} ({project.code})",
                project.name,
                f"{base}/register?item={risk.risk_id}",
            )


def render_calendar(events: Sequence[CalendarEvent], origin: str) -> str:
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{APP_NAME}//Calendario//ES",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{APP_NAME}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]
    for event in sorted(events, key=lambda e: (e.day, e.title)):
        following = event.day + dt.timedelta(days=1)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{event.uid}@atalaya",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{event.day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{following:%Y%m%d}",
            f"SUMMARY:{_escape(event.title)}",
            f"DESCRIPTION:{_escape(event.detail)}",
            f"URL:{origin}{event.path}",
            # Es una fecha de referencia: no ocupa el día de nadie.
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"
