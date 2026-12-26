"""Qué merece la atención de quien dirige el proyecto, por orden de urgencia.

Son reglas sobre los datos, no una opinión del modelo. Las usan el resumen del
proyecto, el informe semanal y el motor local del copiloto.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app import formatting as fmt
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.grading import plural
from app.intelligence.schedule.workload import PersonLoad
from app.schemas.domain import Level, RegisterKind, TaskStatus

Urgency = Literal["critical", "warning", "info"]
_ORDER: dict[Urgency, int] = {"critical": 0, "warning": 1, "info": 2}

_SOON = 14


@dataclass(frozen=True, slots=True)
class AttentionItem:
    kind: str
    urgency: Urgency
    title: str
    detail: str
    # Propuesta de siguiente paso. Es una recomendación, no un hecho.
    action: str
    ref_type: Literal["task", "risk", "register", "person"]
    ref_key: str
    owner: str | None
    # A mayor peso, antes aparece dentro de su urgencia.
    weight: float


def _days(count: int) -> str:
    return plural(count, "día", "días")


def _tasks(analysis: ProjectAnalysis) -> list[AttentionItem]:
    today = analysis.data.as_of
    items = []
    planned = {t.key: t for t in analysis.schedule.tasks}
    waiting: dict[str, int] = {}
    for task in analysis.data.tasks:
        for dependency in task.depends_on:
            waiting[dependency] = waiting.get(dependency, 0) + (1 if task.is_open else 0)

    for task in analysis.data.tasks:
        if not task.is_open or (current := planned.get(task.task_id)) is None:
            continue
        late = task.days_late(today)
        held = waiting.get(task.task_id, 0)
        chain = f" y {plural(held, 'tarea espera', 'tareas esperan')} por ella" if held else ""
        if task.status is TaskStatus.BLOCKED:
            age = (today - task.blocked_since).days if task.blocked_since else None
            since = f"Bloqueada desde hace {_days(age)}" if age else "Bloqueada"
            reason = f" ({task.blocked_reason})" if task.blocked_reason else ""
            items.append(
                AttentionItem(
                    kind="blocked",
                    urgency="critical" if current.critical or (age or 0) >= 10 else "warning",
                    title=task.task,
                    detail=f"{since}{reason}{chain}.",
                    action="Acordar quién la desbloquea y para cuándo",
                    ref_type="task",
                    ref_key=task.task_id,
                    owner=task.owner,
                    weight=40 + (age or 0) + 5 * held,
                )
            )
        elif late > 0:
            where = ""
            if current.critical:
                where = ", está en la ruta crítica" if chain else " y está en la ruta crítica"
            items.append(
                AttentionItem(
                    kind="milestone_overdue" if task.milestone else "overdue",
                    urgency="critical" if current.critical or task.milestone else "warning",
                    title=task.task,
                    detail=f"Venció hace {_days(late)}{where}{chain}.",
                    action="Replanificar la fecha o reforzar la tarea",
                    ref_type="task",
                    ref_key=task.task_id,
                    owner=task.owner,
                    weight=30 + late + 5 * held,
                )
            )
        elif (
            not task.owner
            and not task.milestone
            # Sin fechas no se sabe cuándo empieza: que le falte responsable no corre prisa.
            and (task.planned_start or task.planned_end)
            and current.start <= today + dt.timedelta(days=_SOON)
        ):
            items.append(
                AttentionItem(
                    kind="unassigned",
                    urgency="warning" if current.critical else "info",
                    title=task.task,
                    detail=f"Empieza el {fmt.short_date(current.start)} y no tiene responsable.",
                    action="Asignar una persona",
                    ref_type="task",
                    ref_key=task.task_id,
                    owner=None,
                    weight=10,
                )
            )
    return items


def _milestones(analysis: ProjectAnalysis) -> list[AttentionItem]:
    today = analysis.data.as_of
    if analysis.forecast is None:
        return []
    items = []
    for milestone in analysis.forecast.milestones:
        days = (milestone.planned - today).days
        if not 0 <= days <= 45 or milestone.delay_probability < 50:
            continue
        items.append(
            AttentionItem(
                kind="milestone_at_risk",
                urgency="critical" if milestone.delay_probability >= 75 else "warning",
                title=milestone.title,
                detail=(
                    f"Previsto el {fmt.short_date(milestone.planned)}. Probabilidad de retraso: "
                    f"{fmt.chance(milestone.delay_probability)}. Fecha prudente: "
                    f"{fmt.short_date(milestone.p80)}."
                ),
                action="Avisar del desvío o simular alternativas",
                ref_type="task",
                ref_key=milestone.key,
                owner=None,
                weight=20 + milestone.delay_probability / 5,
            )
        )
    return items


def _register(analysis: ProjectAnalysis) -> list[AttentionItem]:
    today = analysis.data.as_of
    items = []
    for item in analysis.data.register or ():
        if not item.is_open:
            continue
        age = item.age_days(today) or 0
        if item.kind is RegisterKind.DECISION and item.due_date and item.due_date < today:
            late = (today - item.due_date).days
            who = "del cliente" if item.from_customer else "interna"
            items.append(
                AttentionItem(
                    kind="decision_overdue",
                    urgency="critical" if late >= 10 else "warning",
                    title=item.title,
                    detail=f"Decisión {who} pendiente: debía tomarse hace {_days(late)}.",
                    action="Escalar la decisión con una propuesta concreta",
                    ref_type="register",
                    ref_key=item.item_id,
                    owner=item.owner,
                    weight=35 + late,
                )
            )
        elif item.kind is RegisterKind.ISSUE and item.severity is Level.HIGH:
            items.append(
                AttentionItem(
                    kind="high_issue",
                    urgency="critical" if age >= 14 else "warning",
                    title=item.title,
                    detail=f"Incidencia alta abierta desde hace {_days(age)}.",
                    action="Acordar la fecha de resolución"
                    if item.owner
                    else "Fijar responsable y fecha de resolución",
                    ref_type="register",
                    ref_key=item.item_id,
                    owner=item.owner,
                    weight=25 + age,
                )
            )
    return items


def _risks(analysis: ProjectAnalysis) -> list[AttentionItem]:
    return [
        AttentionItem(
            kind="unmitigated_risk",
            urgency="warning" if risk.severity_score >= 9 else "info",
            title=risk.description,
            detail="Riesgo alto sin plan de mitigación.",
            action="Definir la mitigación"
            if risk.owner
            else "Definir la mitigación y quién la lleva",
            ref_type="risk",
            ref_key=risk.risk_id,
            owner=risk.owner,
            weight=15 + risk.severity_score,
        )
        for risk in analysis.data.risks
        if risk.is_open and risk.severity_score >= 6 and not risk.mitigation
    ]


def _people(workload: Sequence[PersonLoad]) -> list[AttentionItem]:
    items = []
    for person in workload:
        near = [w.load_pct for w in person.weeks[:3] if w.load_pct is not None]
        peak = max(near, default=0)
        if peak <= 120:
            continue
        items.append(
            AttentionItem(
                kind="overload",
                urgency="warning" if peak >= 150 else "info",
                title=person.name,
                detail=f"Carga del {fmt.quantity(peak, 'pct')} en las próximas tres semanas.",
                action="Repartir tareas o mover fechas",
                ref_type="person",
                ref_key=person.name,
                owner=person.name,
                weight=min(peak / 10, 30),
            )
        )
    return items


def attention_items(
    analysis: ProjectAnalysis, workload: Sequence[PersonLoad] = ()
) -> tuple[AttentionItem, ...]:
    items = [
        *_tasks(analysis),
        *_milestones(analysis),
        *_register(analysis),
        *_risks(analysis),
        *_people(workload),
    ]
    return tuple(sorted(items, key=lambda i: (_ORDER[i.urgency], -i.weight, i.title)))
