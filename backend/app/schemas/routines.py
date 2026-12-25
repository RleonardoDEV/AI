"""Rutinas: cuándo se ponen en marcha y qué hacen."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from app.schemas.inputs import Input, Person

TimeOfDay = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
RoutineName = Annotated[str, StringConstraints(min_length=1, max_length=120)]


class CalendarTrigger(Input):
    """Cada día laborable, un día de la semana o un día del mes."""

    kind: Literal["calendar"] = "calendar"
    every: Literal["day", "week", "month"] = "week"
    # 0 = lunes. Solo cuenta si es semanal.
    weekday: int = Field(default=0, ge=0, le=6)
    # 0 = último día laborable. Solo cuenta si es mensual.
    day: int = Field(default=1, ge=0, le=28)
    at: TimeOfDay = "08:00"


class ItemTrigger(Input):
    """Algo del plan lleva demasiado tiempo así, o está a punto de vencer."""

    kind: Literal["blocked", "overdue", "due", "undecided"]
    # Días que lleva bloqueada o vencida, o que faltan para que venza.
    days: int = Field(default=3, ge=0, le=90)


class HealthTrigger(Input):
    """Un proyecto llega a este estado o a uno peor."""

    kind: Literal["health"] = "health"
    level: Literal["YELLOW", "ORANGE", "RED"] = "ORANGE"


class KpiTrigger(Input):
    """El indicador de un proyecto cruza un valor."""

    kind: Literal["kpi"] = "kpi"
    kpi: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    op: Literal["below", "above"]
    value: float


Trigger = Annotated[
    CalendarTrigger | ItemTrigger | HealthTrigger | KpiTrigger, Field(discriminator="kind")
]


class NotifyAction(Input):
    """Deja un aviso en la bandeja."""

    kind: Literal["notify"] = "notify"
    # `owner`: a cada responsable, solo lo suyo.
    to: Literal["me", "lead", "owner", "team"] = "me"
    message: Annotated[str, StringConstraints(min_length=1, max_length=300)] | None = None


class ReportAction(Input):
    """Crea un informe con los datos de ese momento y avisa de que está listo."""

    kind: Literal["report"] = "report"
    template: Annotated[str, StringConstraints(max_length=40)]
    to: Literal["me", "lead", "team"] = "me"


class TaskAction(Input):
    """Añade una tarea al plan: una revisión o un cierre que se repite."""

    kind: Literal["task"] = "task"
    title: Annotated[str, StringConstraints(min_length=1, max_length=240)]
    owner: Person | None = None
    # Días laborables que se dan para hacerla.
    due_in: int = Field(default=5, ge=0, le=60)


Action = Annotated[NotifyAction | ReportAction | TaskAction, Field(discriminator="kind")]


class RoutineIn(Input):
    # Sin nombre, el que describe lo que hace.
    name: RoutineName | None = None
    # Vacío = todos los proyectos que ve quien la crea.
    project_id: uuid.UUID | None = None
    trigger: Trigger
    action: Action
    is_enabled: bool = True

    @model_validator(mode="after")
    def _makes_sense(self) -> Self:
        by_calendar = isinstance(self.trigger, CalendarTrigger)
        match self.action:
            case NotifyAction(to="owner") if not isinstance(self.trigger, ItemTrigger):
                raise ValueError(
                    "Solo se puede avisar a cada responsable de tareas o de decisiones."
                )
            case NotifyAction(message=None) if by_calendar:
                raise ValueError("Escribe el mensaje del aviso.")
            case TaskAction() if self.project_id is None:
                raise ValueError("Elige en qué proyecto se crea la tarea.")
            case NotifyAction(to=("lead" | "team")) | ReportAction(to=("lead" | "team")) if (
                self.project_id is None and (by_calendar or isinstance(self.action, ReportAction))
            ):
                raise ValueError("Para avisar a otras personas, elige un proyecto.")
        return self
