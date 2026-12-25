"""Lo que está a nombre de quien pregunta."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import Field

from app import formatting as fmt
from app.assistant.toolbox import (
    ALL,
    MAX_ROWS,
    PORTFOLIO,
    Place,
    ScopeArgs,
    Scoped,
    Toolbox,
    ToolOutput,
    tool,
)
from app.assistant.tools.status import FACT, RECOMMENDATION
from app.intelligence.grading import plural
from app.intelligence.mywork import WorkGroup, WorkItem, focus
from app.services.work import gather_work

# Además de por dónde empezar. El total se dice siempre.
_MAX_REST = 5
_SOURCES = {"task": "project_plan", "risk": "risks"}
_NAMES = {
    "all": ("asunto abierto", "asuntos abiertos"),
    "task": ("tarea abierta", "tareas abiertas"),
    "risk": ("riesgo abierto", "riesgos abiertos"),
    "issue": ("incidencia abierta", "incidencias abiertas"),
    "change": ("cambio por resolver", "cambios por resolver"),
    "decision": ("decisión pendiente", "decisiones pendientes"),
}


class MyWorkArgs(ScopeArgs):
    kind: Literal["all", "task", "risk", "issue", "change", "decision"] = Field(
        default="all", description="Qué clase de asuntos interesan."
    )


def _place(scoped: Scoped, item: WorkItem) -> Place:
    return scoped.at(_SOURCES.get(item.kind, "register"), item.key)


def _named(scoped: Scoped, item: WorkItem) -> str:
    return f"«{item.title}» ({scoped.project.code} · {item.key})"


def _note(item: WorkItem, today: dt.date) -> str:
    """Lo que hace falta saber de cada asunto, en media línea."""
    if item.group is WorkGroup.WAITING:
        if item.waiting_for:
            return f"espera a {fmt.join([f'«{t}»' for t in item.waiting_for[:3]])}"
        return f"bloqueada: {item.blocked_reason}" if item.blocked_reason else "bloqueada"
    if item.due is None:
        return "sin fecha"
    if item.due < today:
        return f"venció el {fmt.short_date(item.due)}"
    return "vence hoy" if item.due == today else f"hasta el {fmt.short_date(item.due)}"


@tool(
    "get_my_work",
    "Mirando lo que tienes a tu nombre",
    """Lo que está a nombre de quien pregunta: tareas, riesgos, incidencias, cambios y decisiones
    abiertas en sus proyectos, por dónde conviene empezar y por qué, y qué espera a otros. Úsala
    para «¿qué tengo pendiente?», «mis tareas» o «¿por dónde empiezo?».""",
    MyWorkArgs,
)
async def get_my_work(box: Toolbox, args: MyWorkArgs) -> ToolOutput:
    # «Mi trabajo» es de todos los proyectos aunque haya uno abierto, salvo que se pida otro.
    scoped = await box.load(box.some(args.project or ALL))
    by_id = {s.project.id: s for s in scoped}
    since = box.settings.calendar().shift(box.today, -1)
    work = gather_work(
        [(s.project, s.analysis) for s in scoped], box.principal.user.name, box.today, since
    )
    mine = [(by_id[p.id], i) for p, i in work.items if args.kind in ("all", i.kind)]
    if not mine:
        return ToolOutput(
            [box.say(f"No hay ningún {_NAMES[args.kind][0]} a tu nombre.", PORTFOLIO)]
            if args.kind in ("all", "risk", "change")
            else [box.say(f"No hay ninguna {_NAMES[args.kind][0]} a tu nombre.", PORTFOLIO)]
        )
    count = {g: sum(i.group is g for _, i in mine) for g in WorkGroup}
    parts = [
        text
        for number, text in (
            (count[WorkGroup.OVERDUE], f"{count[WorkGroup.OVERDUE]} con la fecha vencida"),
            (count[WorkGroup.TODAY], f"{count[WorkGroup.TODAY]} para hoy o ya en marcha"),
            (count[WorkGroup.WAITING], f"{count[WorkGroup.WAITING]} a la espera de otros"),
        )
        if number
    ]
    lead = f"Tienes {plural(len(mine), *_NAMES[args.kind])} a tu nombre"
    lead += f": {fmt.join(parts)}." if parts else ", sin nada vencido ni para hoy."
    data = [
        {
            "project": s.project.code,
            "key": i.key,
            "kind": i.kind,
            "title": i.title,
            "group": i.group.value,
            "due": i.due,
            "status": i.status,
            "waiting_for": list(i.waiting_for),
        }
        for s, i in mine[:MAX_ROWS]
    ]
    output = box.listing(lead, PORTFOLIO, data)
    first = focus([i for _, i in mine])
    where = {id(i): s for s, i in mine}
    for number, item in enumerate(first):
        start = "Empieza por" if number == 0 else "Después,"
        why = (item.why or "")[:1].lower() + (item.why or "")[1:]
        text = f"{start} {_named(where[id(item)], item)}: {why}."
        output.findings.append(box.say(text, _place(where[id(item)], item), RECOMMENDATION))
    rest = [(s, i) for s, i in mine if i not in first]
    for s, item in rest[:_MAX_REST]:
        text = f"{_named(s, item)}: {_note(item, box.today)}."
        output.findings.append(box.say(text, _place(s, item), FACT))
    if work.done and args.kind in ("all", "task"):
        titles = fmt.join([f"«{d.title}»" for _, d in work.done[:5]])
        text = f"Desde el {fmt.weekday(since)} has terminado {titles}."
        output.findings.append(box.say(text, PORTFOLIO, FACT))
    return output
