"""Cambios que el copiloto propone y una persona confirma (ADR-009).

Una propuesta es un dato guardado junto al mensaje. No hace nada hasta que quien
pregunta la aplica, con sus propios permisos y una sola vez.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app import formatting as fmt
from app import labels
from app.schemas.domain import (
    Level,
    RegisterKind,
    RegisterStatus,
    RiskStatus,
    TaskRow,
    TaskStatus,
)
from app.schemas.inputs import RegisterIn, ReportIn, RiskIn, TaskIn, TaskPatch
from app.schemas.routines import RoutineIn


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateTask(_Item):
    """Tarea nueva."""

    kind: Literal["create_task"] = "create_task"
    body: TaskIn


class UpdateTask(_Item):
    """Cambio en una tarea que ya existe. Solo los campos que cambian."""

    kind: Literal["update_task"] = "update_task"
    task: str = Field(max_length=40, description="Código de la tarea.")
    body: TaskPatch


class CreateRisk(_Item):
    """Riesgo nuevo."""

    kind: Literal["create_risk"] = "create_risk"
    body: RiskIn


class CreateRegister(_Item):
    """Incidencia, cambio o decisión nueva."""

    kind: Literal["create_register"] = "create_register"
    body: RegisterIn


class CreateReport(_Item):
    """Informe a partir de una plantilla. Los proyectos ya vienen resueltos y autorizados."""

    kind: Literal["create_report"] = "create_report"
    body: ReportIn


class CreateRoutine(_Item):
    """Rutina nueva: un aviso, un informe o una tarea que se repite sola."""

    kind: Literal["create_routine"] = "create_routine"
    body: RoutineIn


class TakeBaseline(_Item):
    """Línea base: el plan de hoy guardado, para comparar con él más adelante."""

    kind: Literal["take_baseline"] = "take_baseline"
    name: str = Field(min_length=1, max_length=120)
    # Vacío = será la de referencia si es la primera.
    is_reference: bool | None = None


class Replan(_Item):
    """Reajuste del plan. Al aplicarlo se vuelve a calcular con las mismas opciones."""

    kind: Literal["replan"] = "replan"
    # Versión del plan que se ha enseñado: si cambia, hay que volver a mirarlo.
    revision: str
    as_of: dt.date
    pull_forward: bool = False


# Lo que se puede cambiar en un proyecto.
ProjectChange = Annotated[
    CreateTask | UpdateTask | CreateRisk | CreateRegister, Field(discriminator="kind")
]
ProposalItem = Annotated[
    CreateTask
    | UpdateTask
    | CreateRisk
    | CreateRegister
    | CreateReport
    | CreateRoutine
    | TakeBaseline
    | Replan,
    Field(discriminator="kind"),
]


class Proposal(BaseModel):
    """Propuesta guardada con el mensaje y mostrada para confirmarla."""

    id: str
    # Vacío cuando no es de un proyecto concreto: un informe de cartera.
    project_id: uuid.UUID | None
    project: str
    title: str
    # (campo, valor nuevo) ya redactados. Lo que se confirma es lo que se lee.
    details: list[tuple[str, str]]
    item: ProposalItem
    status: Literal["pending", "applied"] = "pending"
    # Código del elemento creado o cambiado. En un informe o una rutina, su identificador.
    result: str | None = None

    @field_serializer("item")
    def _only_what_changes(self, item: ProposalItem) -> dict[str, Any]:
        """Guarda solo lo que se ha indicado.

        En un cambio, un campo a nulo borra su valor y uno ausente no lo toca. Si al
        guardar se rellenaran los ausentes, aplicar «márcala como terminada» dejaría
        la tarea sin responsable ni fechas.
        """
        return {"kind": item.kind, **item.model_dump(mode="json", exclude_unset=True)}


_FIELDS = {
    "description": "Descripción",
    "detail": "Detalle",
    "title": "Título",
    "phase": "Fase",
    "owner": "Responsable",
    "status": "Estado",
    "priority": "Prioridad",
    "planned_start": "Inicio planificado",
    "planned_end": "Fin planificado",
    "actual_start": "Inicio real",
    "actual_end": "Fin real",
    "progress_pct": "Avance",
    "estimated_hours": "Horas estimadas",
    "actual_hours": "Horas reales",
    "blocked_since": "Bloqueada desde",
    "blocked_reason": "Motivo del bloqueo",
    "depends_on": "Depende de",
    "checklist": "Lista de comprobación",
    "milestone": "Hito",
    "critical": "Crítica",
    "category": "Categoría",
    "probability": "Probabilidad",
    "impact": "Impacto",
    "mitigation": "Mitigación",
    "due_date": "Fecha límite",
    "severity": "Gravedad",
    "impact_days": "Impacto en plazo",
    "impact_cost": "Impacto en coste",
    "from_customer": "Depende del cliente",
    "identified_on": "Fecha de alta",
    "raised_on": "Fecha de alta",
    "closed_on": "Fecha de cierre",
}
_UNITS = {
    "progress_pct": "pct",
    "estimated_hours": "hours",
    "actual_hours": "hours",
    "impact_days": "days",
    "impact_cost": "currency",
}


def _readable(name: str, value: Any, currency: str) -> str:
    match value:
        case None:
            return "Sin valor"
        case bool():
            return "Sí" if value else "No"
        case TaskStatus():
            return labels.TASK_STATUS[value]
        case RiskStatus():
            return labels.RISK_STATUS[value]
        case RegisterStatus():
            return labels.REGISTER_STATUS[value]
        case RegisterKind():
            return labels.REGISTER_KIND[value]
        case Level():
            return (labels.IMPACT if name == "impact" else labels.LEVEL)[value]
        case int() | float():
            return fmt.quantity(float(value), _UNITS.get(name, "number"), currency)
        case list():
            texts = (v["text"] if isinstance(v, dict) else str(v) for v in value)
            return ", ".join(texts) or "Ninguna"
        case str():
            return value
        case _:
            return fmt.short_date(value)


def _details(changes: Mapping[str, Any], currency: str) -> list[tuple[str, str]]:
    return [
        (_FIELDS[name], _readable(name, value, currency))
        for name, value in changes.items()
        if name in _FIELDS
    ]


def describe(
    item: ProjectChange, tasks: Iterable[TaskRow], currency: str
) -> tuple[str, list[tuple[str, str]]]:
    """(título, detalles) de lo que pasaría al aplicarla."""
    body = item.body.model_dump(exclude_unset=True)
    match item:
        case CreateTask():
            what = "el hito" if item.body.milestone else "la tarea"
            body.pop("title")
            body.pop("milestone", None)
            return f"Crear {what} «{item.body.title}»", _details(body, currency)
        case UpdateTask():
            task = next(t for t in tasks if t.task_id == item.task)
            return f"Cambiar «{task.task}» ({item.task})", _details(body, currency)
        case CreateRisk():
            body.pop("description")
            return f"Registrar el riesgo «{item.body.description}»", _details(body, currency)
        case CreateRegister():
            kind = labels.REGISTER_KIND[item.body.kind].lower()
            article = "el" if item.body.kind is RegisterKind.CHANGE else "la"
            for name in ("title", "kind"):
                body.pop(name)
            return f"Registrar {article} {kind} «{item.body.title}»", _details(body, currency)
