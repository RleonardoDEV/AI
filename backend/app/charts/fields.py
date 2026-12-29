"""Catálogo de conjuntos de datos y campos que se pueden representar."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

from app import labels
from app.intelligence.kpi.metrics import metric_catalog
from app.schemas.domain import (
    ClaimType,
    HealthStatus,
    Level,
    RegisterStatus,
    RiskStatus,
    TaskStatus,
)

FieldKind = Literal["text", "enum", "flag", "date", "number"]
# Significado del color, no el color. Cada interfaz lo traduce al suyo:
# good/warning/serious/critical son estados; muted, lo que no cuenta;
# low/mid/high, una escala ordenada de un solo tono.
Tone = Literal["good", "warning", "serious", "critical", "info", "muted", "low", "mid", "high"]


@dataclass(frozen=True, slots=True)
class Option:
    label: str
    tone: Tone | None = None
    # Cómo se describe el conjunto filtrado por este valor: «Abiertas».
    phrase: str | None = None


@dataclass(frozen=True, slots=True)
class FieldDef:
    key: str
    label: str
    kind: FieldKind
    unit: str = "count"
    # Valores posibles en su orden natural.
    options: Mapping[str, Option] = field(default_factory=dict)
    empty: str = "Sin dato"
    claim: ClaimType = ClaimType.FACT
    # Métrica de proyecto: se combina como dice su catálogo, no como se pida.
    is_metric: bool = False

    @property
    def is_level(self) -> bool:
        """Escala alto-medio-bajo: en una matriz se dibuja entera aunque falten casos."""
        return set(self.options) == {level.value for level in Level}


@dataclass(frozen=True, slots=True)
class DatasetDef:
    key: str
    label: str
    # Qué se cuenta: "3 tareas".
    noun: str
    description: str
    source: str
    fields: Mapping[str, FieldDef]
    # Campo que nombra cada registro.
    title_field: str
    # Valores que no cuentan salvo que se pregunte por ese campo.
    hidden: Mapping[str, frozenset[str]] = field(default_factory=dict)
    hidden_note: str | None = None
    has_metrics: bool = False
    default_date: str | None = None


_HEALTH: dict[HealthStatus, Tone] = {
    HealthStatus.GREEN: "good",
    HealthStatus.YELLOW: "warning",
    HealthStatus.ORANGE: "serious",
    HealthStatus.RED: "critical",
    HealthStatus.UNKNOWN: "muted",
}
_TASK: dict[TaskStatus, Tone] = {
    TaskStatus.DONE: "good",
    TaskStatus.IN_PROGRESS: "info",
    TaskStatus.BLOCKED: "critical",
    TaskStatus.NOT_STARTED: "muted",
    TaskStatus.CANCELLED: "muted",
}
HEALTH_OPTIONS = {s.value: Option(labels.HEALTH[s], _HEALTH[s]) for s in _HEALTH}
TASK_OPTIONS = {s.value: Option(labels.TASK_STATUS[s], _TASK[s]) for s in _TASK}
_LEVELS: dict[Level, Tone] = {Level.HIGH: "high", Level.MEDIUM: "mid", Level.LOW: "low"}
LEVEL_OPTIONS = {v.value: Option(labels.LEVEL[v], tone) for v, tone in _LEVELS.items()}
IMPACT_OPTIONS = {v.value: Option(labels.IMPACT[v], tone) for v, tone in _LEVELS.items()}
RISK_OPTIONS = {s.value: Option(labels.RISK_STATUS[s]) for s in RiskStatus}
REGISTER_OPTIONS = {s.value: Option(labels.REGISTER_STATUS[s]) for s in RegisterStatus}


def _text(key: str, label: str, empty: str = "Sin dato") -> FieldDef:
    return FieldDef(key, label, "text", empty=empty)


def _enum(key: str, label: str, options: Mapping[str, Option]) -> FieldDef:
    return FieldDef(key, label, "enum", options=options)


def _flag(key: str, label: str, yes: str, no: str) -> FieldDef:
    """`yes` y `no` dicen qué se está viendo cuando se filtra por el campo."""
    return FieldDef(
        key,
        label,
        "flag",
        options={"true": Option("Sí", phrase=yes), "false": Option("No", phrase=no)},
    )


def _date(key: str, label: str, claim: ClaimType = ClaimType.FACT) -> FieldDef:
    return FieldDef(key, label, "date", claim=claim)


def _number(key: str, label: str, unit: str, claim: ClaimType = ClaimType.FACT) -> FieldDef:
    return FieldDef(key, label, "number", unit, claim=claim)


# Presentes en todos los conjuntos: permiten cortar cualquier dato por cartera.
_PROJECT_FIELDS = (
    _text("project", "Proyecto"),
    _text("client", "Cliente", "Sin cliente"),
    _text("program", "Tipo de proyecto", "Sin tipo"),
    _text("manager", "Dirección del proyecto", "Sin asignar"),
)

_TASK_FIELDS = (
    _text("title", "Tarea"),
    _text("key", "Clave"),
    _text("owner", "Responsable", "Sin responsable"),
    _text("phase", "Fase", "Sin fase"),
    _enum("status", "Estado", TASK_OPTIONS),
    _enum("priority", "Prioridad", LEVEL_OPTIONS),
    _flag("open", "Abierta", "Abiertas", "Terminadas"),
    _flag("overdue", "Vencida", "Vencidas", "Sin vencer"),
    _flag("critical", "Marcada como crítica", "Críticas", "No críticas"),
    _flag("on_critical_path", "En la ruta crítica", "Ruta crítica", "Fuera de la ruta crítica"),
    _date("planned_start", "Inicio planificado"),
    _date("planned_end", "Fin planificado"),
    _date("actual_start", "Inicio real"),
    _date("actual_end", "Fin real"),
    _date("forecast_end", "Fin previsto", ClaimType.INFERENCE),
    _number("estimated_hours", "Horas estimadas", "hours"),
    _number("actual_hours", "Horas reales", "hours"),
    _number("remaining_hours", "Horas pendientes", "hours", ClaimType.INFERENCE),
    _number("progress_pct", "Avance", "pct"),
    _number("delay_days", "Días de retraso", "days"),
    _number("slip_days", "Desvío previsto (días laborables)", "days", ClaimType.INFERENCE),
    _number("float_days", "Holgura (días laborables)", "days", ClaimType.INFERENCE),
    _number("blocked_days", "Días bloqueada", "days"),
    _text("blocked_reason", "Motivo del bloqueo", "Sin motivo"),
)
_MILESTONE_FIELDS = (
    _text("title", "Hito"),
    _text("key", "Clave"),
    _enum("status", "Estado", TASK_OPTIONS),
    _flag("open", "Pendiente", "Pendientes", "Cumplidos"),
    _flag("overdue", "Vencido", "Vencidos", "Sin vencer"),
    _date("planned_end", "Fecha planificada"),
    _date("actual_end", "Fecha real"),
    _date("forecast_end", "Fecha prevista", ClaimType.INFERENCE),
    _number("slip_days", "Desvío previsto (días laborables)", "days", ClaimType.INFERENCE),
    _number("delay_probability", "Probabilidad de retraso", "chance", ClaimType.PREDICTION),
)
_RISK_FIELDS = (
    _text("title", "Riesgo"),
    _text("key", "Clave"),
    _text("category", "Categoría", "Sin categoría"),
    _enum("probability", "Probabilidad", LEVEL_OPTIONS),
    _enum("impact", "Impacto", IMPACT_OPTIONS),
    _text("owner", "Responsable", "Sin responsable"),
    _enum("status", "Estado", RISK_OPTIONS),
    _flag("mitigated", "Con plan de mitigación", "Con mitigación", "Sin plan de mitigación"),
    _date("identified_on", "Fecha de alta"),
    _date("due_date", "Fecha límite"),
    _number("exposure", "Exposición", "points"),
    _number("age_days", "Días abierto", "days"),
)


def _register_fields(title: str, ending: str) -> tuple[FieldDef, ...]:
    return (
        _text("title", title),
        _text("key", "Clave"),
        _enum("status", "Estado", REGISTER_OPTIONS),
        _enum("severity", "Gravedad", LEVEL_OPTIONS),
        _flag("open", "Abierta", f"Abiert{ending}s", f"Cerrad{ending}s"),
        _flag("overdue", "Fuera de plazo", "Fuera de plazo", "En plazo"),
        _flag("from_customer", "Depende del cliente", "Del cliente", f"Intern{ending}s"),
        _text("owner", "Responsable", "Sin responsable"),
        _date("raised_on", "Fecha de alta"),
        _date("due_date", "Fecha límite"),
        _date("closed_on", "Fecha de cierre"),
        _number("age_days", "Días abierta", "days"),
        _number("impact_days", "Impacto en plazo", "days"),
        _number("impact_cost", "Impacto en coste", "currency"),
    )


_BUDGET_FIELDS = (
    _text("title", "Partida"),
    _text("category", "Categoría", "Sin categoría"),
    _date("period", "Periodo"),
    _number("planned_amount", "Presupuesto", "currency"),
    _number("actual_amount", "Gasto real", "currency"),
    _number("variance_amount", "Desvío", "currency"),
)
_PEOPLE_FIELDS = (
    _text("title", "Persona"),
    _text("role", "Función", "Sin función"),
    _flag("key_resource", "Recurso clave", "Personas clave", "Resto del equipo"),
    _number("allocation_pct", "Asignación", "pct"),
    _number("open_tasks", "Tareas abiertas", "count"),
    _number("remaining_hours", "Horas pendientes", "hours", ClaimType.INFERENCE),
    _number("absent_days", "Días de ausencia en cuatro semanas", "days"),
)
_WORKLOAD_FIELDS = (
    _text("title", "Persona"),
    _text("role", "Función", "Sin función"),
    _date("week", "Semana"),
    _number("hours", "Horas planificadas", "hours", ClaimType.INFERENCE),
    _number("capacity", "Horas disponibles", "hours"),
)


def _metric_fields() -> tuple[FieldDef, ...]:
    predictive = {"delay_probability", "milestone_delay_probability"}
    return tuple(
        FieldDef(
            m.key,
            m.label,
            "number",
            m.unit,
            claim=(
                ClaimType.PREDICTION
                if m.key in predictive or m.key.startswith("forecast_")
                else ClaimType.FACT
            ),
            is_metric=True,
        )
        for m in metric_catalog().values()
    )


def _dataset(
    key: str,
    label: str,
    noun: str,
    description: str,
    source: str,
    fields: tuple[FieldDef, ...],
    **extra: object,
) -> DatasetDef:
    own = {f.key: f for f in (*fields, *_PROJECT_FIELDS)}
    return DatasetDef(
        key=key,
        label=label,
        noun=noun,
        description=description,
        source=source,
        fields=own,
        title_field=str(extra.pop("title_field", "title")),
        **extra,  # type: ignore[arg-type]
    )


@lru_cache(maxsize=1)
def datasets() -> dict[str, DatasetDef]:
    metrics = _metric_fields()
    closed_risks = frozenset({RiskStatus.CLOSED.value, RiskStatus.ACCEPTED.value})
    items = (
        _dataset(
            "tasks",
            "Tareas",
            "tareas",
            "Trabajo del plan, sin contar los hitos.",
            "Plan",
            _TASK_FIELDS,
            hidden={"status": frozenset({TaskStatus.CANCELLED.value})},
            hidden_note="sin canceladas",
            default_date="planned_end",
        ),
        _dataset(
            "milestones",
            "Hitos",
            "hitos",
            "Fechas clave con su previsión.",
            "Plan",
            _MILESTONE_FIELDS,
            hidden={"status": frozenset({TaskStatus.CANCELLED.value})},
            default_date="planned_end",
        ),
        _dataset(
            "risks",
            "Riesgos",
            "riesgos",
            "Registro de riesgos. Por defecto, los abiertos.",
            "Riesgos",
            _RISK_FIELDS,
            hidden={"status": closed_risks},
            hidden_note="solo abiertos",
            default_date="identified_on",
        ),
        _dataset(
            "issues",
            "Incidencias",
            "incidencias",
            "Problemas ya ocurridos, abiertos y cerrados.",
            "Registro",
            _register_fields("Incidencia", "a"),
            default_date="raised_on",
        ),
        _dataset(
            "changes",
            "Cambios de alcance",
            "cambios",
            "Peticiones de cambio con su impacto.",
            "Registro",
            _register_fields("Cambio", "o"),
            default_date="raised_on",
        ),
        _dataset(
            "decisions",
            "Decisiones",
            "decisiones",
            "Decisiones pendientes y tomadas.",
            "Registro",
            _register_fields("Decisión", "a"),
            default_date="raised_on",
        ),
        _dataset(
            "budget",
            "Presupuesto",
            "partidas",
            "Importes planificados y gastados por categoría y mes.",
            "Presupuesto",
            _BUDGET_FIELDS,
            default_date="period",
        ),
        _dataset(
            "people",
            "Equipo",
            "asignaciones",
            "Personas asignadas a cada proyecto.",
            "Equipo",
            _PEOPLE_FIELDS,
        ),
        _dataset(
            "workload",
            "Carga semanal",
            "semanas-persona",
            "Horas pendientes repartidas en las próximas diez semanas.",
            "Plan y equipo",
            _WORKLOAD_FIELDS,
            default_date="week",
        ),
        _dataset(
            "projects",
            "Proyectos",
            "proyectos",
            "Situación actual de cada proyecto, con todas sus métricas y KPIs.",
            "Análisis de hoy",
            (_enum("health", "Salud", HEALTH_OPTIONS), *metrics),
            title_field="project",
            has_metrics=True,
        ),
        _dataset(
            "history",
            "Evolución semanal",
            "fotos semanales",
            "Métricas y KPIs de cada semana, con hoy como último punto.",
            "Fotos semanales",
            (_date("date", "Semana"), _enum("health", "Salud", HEALTH_OPTIONS), *metrics),
            title_field="project",
            has_metrics=True,
            default_date="date",
        ),
    )
    return {d.key: d for d in items}
