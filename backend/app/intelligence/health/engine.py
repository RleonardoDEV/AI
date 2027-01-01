"""Motor de Project Health.

ADR-005: esto es código determinista, no un LLM. La misma entrada produce
siempre la misma salida, y cada razón lleva su evidencia.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app import formatting as fmt
from app.intelligence.evidence import EXCEL_SOURCES, Evidence, EvidenceLedger, SourceRef
from app.intelligence.grading import grade as _grade
from app.intelligence.grading import plural
from app.schemas.domain import (
    BudgetRow,
    ClaimType,
    HealthDimension,
    HealthStatus,
    Level,
    RegisterKind,
    RegisterRow,
    RegisterStatus,
    ResourceRow,
    RiskRow,
    TaskRow,
    TaskStatus,
)

RULES_PATH = Path(__file__).parent / "rules.yaml"


@lru_cache(maxsize=1)
def load_rules(path: Path = RULES_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


@dataclass(frozen=True, slots=True)
class PlanReference:
    """Línea base contra la que se mide si el proyecto va al día."""

    name: str
    taken_on: dt.date
    # Tarea → (inicio, fin) que tenía entonces.
    dates: Mapping[str, tuple[dt.date, dt.date]]
    # Horas estimadas del plan entonces. None si no las llevaba.
    hours: float | None = None

    @property
    def end(self) -> dt.date | None:
        return max((end for _, end in self.dates.values()), default=None)


@dataclass(frozen=True, slots=True)
class ProjectData:
    """Todo lo que el motor necesita. Se construye desde la ingesta."""

    project_name: str
    as_of: dt.date
    tasks: tuple[TaskRow, ...] = ()
    risks: tuple[RiskRow, ...] = ()
    resources: tuple[ResourceRow, ...] = ()
    budget: tuple[BudgetRow, ...] = ()
    # None = el proyecto no lleva registro y sus dimensiones son UNKNOWN. Una
    # tupla vacía sí es un dato: hay registro y no hay nada abierto.
    register: tuple[RegisterRow, ...] | None = None
    committed_end: dt.date | None = None
    # None = no hay línea base: se mide contra las fechas que tiene el plan hoy.
    reference: PlanReference | None = None
    # Coste proyectado al cierre, si el plan declara avance.
    eac_variance_pct: float | None = None
    # Días naturales entre el fin previsto y el comprometido.
    projected_slip_days: int | None = None
    # Fuentes cuya proporción de filas en cuarentena supera el umbral. Las
    # dimensiones que dependen de ellas se marcan UNKNOWN en lugar de
    # calcularse con la mitad de las filas (docs/00, P4).
    unreliable_sources: frozenset[str] = frozenset()
    sources: Mapping[str, SourceRef] = field(default_factory=lambda: EXCEL_SOURCES)

    def source(self, name: str) -> SourceRef:
        return self.sources.get(name) or EXCEL_SOURCES[name]


@dataclass(frozen=True, slots=True)
class Reason:
    text: str
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class DimensionResult:
    dimension: HealthDimension
    status: HealthStatus
    reasons: tuple[Reason, ...]

    @property
    def is_known(self) -> bool:
        return self.status is not HealthStatus.UNKNOWN


@dataclass(frozen=True, slots=True)
class HealthResult:
    project_name: str
    as_of: dt.date
    rules_version: str
    overall: HealthStatus
    dimensions: tuple[DimensionResult, ...]

    def dimension(self, name: HealthDimension) -> DimensionResult | None:
        return next((d for d in self.dimensions if d.dimension is name), None)

    @property
    def all_reasons(self) -> tuple[Reason, ...]:
        return tuple(r for d in self.dimensions for r in d.reasons)


def _worst(statuses: Sequence[HealthStatus]) -> HealthStatus:
    known = [s for s in statuses if s is not HealthStatus.UNKNOWN]
    return max(known, key=lambda s: s.rank) if known else HealthStatus.UNKNOWN


def _unknown(
    dimension: HealthDimension, ledger: EvidenceLedger, why: str
) -> DimensionResult:
    """Una dimensión sin datos fiables es UNKNOWN, nunca GREEN."""
    evidence = ledger.record(
        claim_type=ClaimType.FACT,
        source_system="rules",
        source_kind="data_availability",
        summary=why,
    )
    return DimensionResult(dimension, HealthStatus.UNKNOWN, (Reason(why, evidence),))


def _assess_schedule(
    data: ProjectData, rules: dict[str, Any], ledger: EvidenceLedger
) -> DimensionResult:
    if bad := sorted(data.unreliable_sources & {"project_plan"}):
        return _unreliable(HealthDimension.SCHEDULE, ledger, bad)
    if not data.tasks:
        return _unknown(HealthDimension.SCHEDULE, ledger, _NO_TASKS)

    thresholds = rules["schedule"]
    plan = data.source("project_plan")
    open_tasks = [t for t in data.tasks if t.is_open]
    if open_tasks and not any(t.planned_end for t in open_tasks):
        why = "Ninguna tarea pendiente tiene fecha de fin."
        return _unknown(HealthDimension.SCHEDULE, ledger, why)
    late = [t for t in open_tasks if t.days_late(data.as_of) > 0]
    late_critical = [t for t in late if t.critical]

    statuses: list[HealthStatus] = []
    reasons: list[Reason] = []

    critical_status = _grade(len(late_critical), thresholds["delayed_critical_tasks"])
    statuses.append(critical_status)
    if late_critical:
        reasons.append(
            Reason(
                plural(len(late_critical), "tarea crítica retrasada", "tareas críticas retrasadas"),
                ledger.fact(
                    f"{len(late_critical)} tareas críticas con fecha de fin superada",
                    source=plan,
                    value={"task_ids": [t.task_id for t in late_critical][:20]},
                ),
            )
        )

    if open_tasks:
        ratio = 100 * len(late) / len(open_tasks)
        statuses.append(_grade(ratio, thresholds["delayed_ratio_pct"]))
        if late:
            reasons.append(
                Reason(
                    f"{ratio:.0f}\u00a0% de las tareas abiertas van con retraso "
                    f"({len(late)} de {len(open_tasks)})",
                    ledger.fact(
                        "Proporción de tareas abiertas retrasadas",
                        source=plan,
                        value={"late": len(late), "open": len(open_tasks)},
                    ),
                )
            )

    milestones = [t for t in open_tasks if t.milestone and t.planned_end is not None]
    if milestones:
        next_milestone = min(milestones, key=lambda t: t.planned_end or dt.date.max)
        delay = next_milestone.days_late(data.as_of)
        statuses.append(_grade(delay, thresholds["next_milestone_delay_days"]))
        if delay > 0:
            reasons.append(
                Reason(
                    f"El hito «{next_milestone.task}» acumula {delay} días de retraso",
                    ledger.fact(
                        f"Hito {next_milestone.task_id} retrasado {delay} días",
                        source=plan,
                        detail=next_milestone.task_id,
                        value={"planned_end": str(next_milestone.planned_end)},
                    ),
                )
            )

    # Un plan sin tareas vencidas hoy puede acabar tarde igualmente.
    if data.projected_slip_days is not None:
        slip = data.projected_slip_days
        slip_status = _grade(slip, thresholds["projected_slip_days"])
        statuses.append(slip_status)
        if slip_status is not HealthStatus.GREEN:
            reasons.append(
                Reason(
                    f"El fin previsto supera en {plural(slip, 'día', 'días')} "
                    "la fecha comprometida",
                    ledger.record(
                        claim_type=ClaimType.INFERENCE,
                        source_system="schedule",
                        source_kind="projection",
                        summary="Fecha de fin prevista frente a la comprometida",
                        locator="Proyección del plan",
                        value={"slip_days": slip},
                    ),
                )
            )

    return DimensionResult(HealthDimension.SCHEDULE, _worst(statuses), tuple(reasons))


def _assess_budget(
    data: ProjectData, rules: dict[str, Any], ledger: EvidenceLedger
) -> DimensionResult:
    if bad := sorted(data.unreliable_sources & {"project_plan", "budget"}):
        return _unreliable(HealthDimension.BUDGET, ledger, bad)
    thresholds = rules["budget"]
    statuses: list[HealthStatus] = []
    reasons: list[Reason] = []

    planned = sum(b.planned_amount or 0 for b in data.budget)
    actual = sum(b.actual_amount or 0 for b in data.budget)
    if planned > 0:
        variance = 100 * (actual - planned) / planned
        statuses.append(_grade(variance, thresholds["cost_variance_pct"]))
        if variance > 0:
            reasons.append(
                Reason(
                    f"{variance:.0f}\u00a0% de desviación de coste sobre lo planificado",
                    ledger.fact(
                        "Desviación de coste",
                        source=data.source("budget"),
                        value={"planned": planned, "actual": actual},
                    ),
                )
            )

    est = sum(t.estimated_hours or 0 for t in data.tasks)
    act = sum(t.actual_hours or 0 for t in data.tasks)
    if est == 0:
        est = sum(b.planned_hours or 0 for b in data.budget)
        act = sum(b.actual_hours or 0 for b in data.budget)
    if est > 0:
        variance = 100 * (act - est) / est
        statuses.append(_grade(variance, thresholds["hours_variance_pct"]))
        if variance > 0:
            reasons.append(
                Reason(
                    f"{variance:.0f}\u00a0% de desviación en horas respecto a lo estimado",
                    ledger.fact(
                        "Desviación de horas",
                        source=data.source("project_plan"),
                        value={"estimated_hours": est, "actual_hours": act},
                    ),
                )
            )

    if data.eac_variance_pct is not None:
        projected = data.eac_variance_pct
        statuses.append(_grade(projected, thresholds["eac_variance_pct"]))
        if projected > thresholds["eac_variance_pct"]["yellow"]:
            reasons.append(
                Reason(
                    f"Al ritmo actual, el coste al cierre superará el presupuesto "
                    f"en un {projected:.0f}\u00a0%",
                    ledger.fact(
                        "Coste proyectado al cierre (EAC) frente al presupuesto",
                        source=data.source("budget"),
                        value={"eac_variance_pct": round(projected, 1)},
                    ),
                )
            )

    if not statuses:
        return _unknown(
            HealthDimension.BUDGET,
            ledger,
            "No hay presupuesto ni horas con que calcularlo.",
        )
    return DimensionResult(HealthDimension.BUDGET, _worst(statuses), tuple(reasons))


# Ventana en la que una ausencia todavía condiciona el trabajo planificado.
_LOOKAHEAD_WORKDAYS = 20


def _absent_workdays(person: ResourceRow, as_of: dt.date) -> float:
    """Días laborables que faltará en las próximas cuatro semanas.

    Excel solo da un total de días, sin fechas: se supone que caen en la ventana.
    """
    has_dates = person.absences or person.available_from or person.available_to
    if not has_dates:
        return min(person.absence_days or 0.0, float(_LOOKAHEAD_WORKDAYS))
    window = [as_of + dt.timedelta(days=i) for i in range(28)]
    return float(
        sum(
            1
            for day in window
            if day.weekday() < 5
            and (
                (person.available_from is not None and day < person.available_from)
                or (person.available_to is not None and day > person.available_to)
                or any(start <= day <= end for start, end in person.absences)
            )
        )
    )


def _team_availability(data: ProjectData) -> float | None:
    """Parte de la capacidad asignada que estará de verdad, en %.

    La dedicación parcial no es falta de disponibilidad: quien está al 30 % y no
    falta ningún día aporta todo lo que se esperaba.
    """
    people = [(r.allocation_pct or 100.0, _absent_workdays(r, data.as_of)) for r in data.resources]
    assigned = sum(share for share, _ in people)
    if assigned <= 0:
        return None
    present = sum(share * (1 - away / _LOOKAHEAD_WORKDAYS) for share, away in people)
    return 100 * present / assigned


def _assess_resources(
    data: ProjectData, rules: dict[str, Any], ledger: EvidenceLedger
) -> DimensionResult:
    if bad := sorted(data.unreliable_sources & {"resources"}):
        return _unreliable(HealthDimension.RESOURCES, ledger, bad)
    if not data.resources:
        return _unknown(HealthDimension.RESOURCES, ledger, "Todavía no hay nadie en el equipo.")

    thresholds = rules["resources"]
    statuses: list[HealthStatus] = []
    reasons: list[Reason] = []

    allocations = [r.allocation_pct for r in data.resources if r.allocation_pct is not None]
    availability = _team_availability(data)
    if availability is not None:
        statuses.append(
            _grade(availability, thresholds["availability_pct"], lower_is_worse=True)
        )
        if availability < thresholds["availability_pct"]["yellow"]:
            reasons.append(
                Reason(
                    f"Disponibilidad del equipo del {availability:.0f}\u00a0% "
                    "en las próximas cuatro semanas",
                    ledger.fact(
                        "Disponibilidad prevista del equipo",
                        source=data.source("resources"),
                        value={"availability_pct": round(availability, 1)},
                    ),
                )
            )

    if allocations:
        overallocated = [r for r in data.resources if (r.allocation_pct or 0) > 100]
        statuses.append(_grade(len(overallocated), thresholds["overallocated_people"]))
        if overallocated:
            reasons.append(
                Reason(
                    plural(len(overallocated), "persona asignada", "personas asignadas")
                    + " por encima del 100\u00a0%",
                    ledger.fact(
                        "Personas sobreasignadas",
                        source=data.source("resources"),
                        value={"people": [r.resource for r in overallocated][:20]},
                    ),
                )
            )

    away = {
        r.resource: days
        for r in data.resources
        if r.key_resource and (days := _absent_workdays(r, data.as_of)) > 0
    }
    if away:
        worst_absence = max(away.values())
        statuses.append(_grade(worst_absence, thresholds["key_resource_absence_days"]))
        reasons.append(
            Reason(
                f"Una persona clave estará ausente {plural(round(worst_absence), 'día', 'días')}",
                ledger.fact(
                    "Ausencia de una persona clave",
                    source=data.source("resources"),
                    value={"days": worst_absence, "people": sorted(away)[:20]},
                ),
            )
        )

    if not statuses:
        return _unknown(
            HealthDimension.RESOURCES,
            ledger,
            "El equipo no tiene dedicación ni ausencias apuntadas.",
        )
    return DimensionResult(HealthDimension.RESOURCES, _worst(statuses), tuple(reasons))


def _assess_dependencies(
    data: ProjectData, rules: dict[str, Any], ledger: EvidenceLedger
) -> DimensionResult:
    if bad := sorted(data.unreliable_sources & {"project_plan"}):
        return _unreliable(HealthDimension.DEPENDENCIES, ledger, bad)
    if not data.tasks:
        return _unknown(HealthDimension.DEPENDENCIES, ledger, _NO_TASKS)

    thresholds = rules["dependencies"]
    plan = data.source("project_plan")
    blocked = [t for t in data.tasks if t.status is TaskStatus.BLOCKED]
    statuses = [_grade(len(blocked), thresholds["blocked_tasks"])]
    reasons: list[Reason] = []

    if blocked:
        reasons.append(
            Reason(
                plural(len(blocked), "tarea bloqueada", "tareas bloqueadas"),
                ledger.fact(
                    plural(len(blocked), "tarea bloqueada", "tareas bloqueadas"),
                    source=plan,
                    value={"task_ids": [t.task_id for t in blocked][:20]},
                ),
            )
        )
        # Con fecha de bloqueo se mide desde ella. Sin ella (los Excel no la
        # traen) se aproxima con el inicio previsto, y así se enuncia.
        dated = [t for t in blocked if t.blocked_since is not None]
        approximate = not dated
        if approximate:
            dated = [t for t in blocked if t.planned_start is not None]

        def since(task: TaskRow) -> dt.date:
            return (task.planned_start if approximate else task.blocked_since) or data.as_of

        if dated:
            oldest = min(dated, key=since)
            days = max(0, (data.as_of - since(oldest)).days)
            statuses.append(_grade(days, thresholds["oldest_block_days"]))
            if days > 0:
                text = (
                    f"La tarea bloqueada más antigua lleva {days} días sin avanzar "
                    f"desde su fecha de inicio prevista"
                    if approximate
                    else f"«{oldest.task}» lleva {days} días bloqueada"
                )
                reasons.append(
                    Reason(
                        text,
                        ledger.fact(
                            f"Bloqueo más antiguo: {oldest.task_id}",
                            source=plan,
                            detail=oldest.task_id,
                            value={"days_blocked": days},
                        ),
                    )
                )

    return DimensionResult(HealthDimension.DEPENDENCIES, _worst(statuses), tuple(reasons))


def _assess_scope(
    data: ProjectData, rules: dict[str, Any], ledger: EvidenceLedger
) -> DimensionResult:
    if data.register is None:
        return _unknown(HealthDimension.SCOPE, ledger, _NO_REGISTER.format("cambios de alcance"))
    thresholds = rules["scope"]
    changes = [r for r in data.register if r.kind is RegisterKind.CHANGE]
    pending = [c for c in changes if c.is_open]
    statuses = [_grade(len(pending), thresholds["open_changes"])]
    reasons: list[Reason] = []
    if pending:
        reasons.append(
            Reason(
                plural(
                    len(pending),
                    "cambio de alcance sin resolver",
                    "cambios de alcance sin resolver",
                ),
                ledger.fact(
                    "Cambios de alcance pendientes",
                    source=data.source("register"),
                    detail="Cambios",
                    value={"items": [c.item_id for c in pending][:20]},
                ),
            )
        )

    approved = sum(
        c.impact_cost or 0 for c in changes if c.status is RegisterStatus.RESOLVED
    )
    planned = sum(b.planned_amount or 0 for b in data.budget)
    if approved > 0 and planned > 0:
        growth = 100 * approved / planned
        statuses.append(_grade(growth, thresholds["approved_growth_pct"]))
        reasons.append(
            Reason(
                f"Los cambios aprobados suman un {fmt.quantity(growth, 'pct')} del presupuesto",
                ledger.fact(
                    "Coste de los cambios aprobados",
                    source=data.source("register"),
                    detail="Cambios",
                    value={"approved_cost": approved, "budget": planned},
                ),
            )
        )
    return DimensionResult(HealthDimension.SCOPE, _worst(statuses), tuple(reasons))


def _assess_quality(
    data: ProjectData, rules: dict[str, Any], ledger: EvidenceLedger
) -> DimensionResult:
    if data.register is None:
        return _unknown(HealthDimension.QUALITY, ledger, _NO_REGISTER.format("incidencias"))
    thresholds = rules["quality"]
    issues = [r for r in data.register if r.kind is RegisterKind.ISSUE]
    opened = [i for i in issues if i.is_open]
    severe = [i for i in opened if i.severity is Level.HIGH]
    statuses = [
        _grade(len(severe), thresholds["open_high_issues"]),
        _grade(len(opened), thresholds["open_issues"]),
    ]
    reasons: list[Reason] = []
    source = data.source("register")
    if opened:
        text = plural(len(opened), "incidencia abierta", "incidencias abiertas")
        if severe:
            text += f", {len(severe)} de severidad alta"
        reasons.append(
            Reason(
                text,
                ledger.fact(
                    "Incidencias abiertas",
                    source=source,
                    detail="Incidencias",
                    value={
                        "open": len(opened),
                        "high": len(severe),
                        "items": [i.item_id for i in (severe or opened)][:20],
                    },
                ),
            )
        )
    reopened = [i for i in issues if i.reopened > 0]
    if reopened:
        ratio = 100 * len(reopened) / len(issues)
        statuses.append(_grade(ratio, thresholds["reopened_pct"]))
        reasons.append(
            Reason(
                f"El {ratio:.0f}\u00a0% de las incidencias se ha reabierto "
                f"({len(reopened)} de {len(issues)})",
                ledger.fact(
                    "Incidencias reabiertas",
                    source=source,
                    detail="Incidencias",
                    value={"reopened": len(reopened), "total": len(issues)},
                ),
            )
        )
    return DimensionResult(HealthDimension.QUALITY, _worst(statuses), tuple(reasons))


def _assess_customer(
    data: ProjectData, rules: dict[str, Any], ledger: EvidenceLedger
) -> DimensionResult:
    if data.register is None:
        return _unknown(HealthDimension.CUSTOMER, ledger, _NO_REGISTER.format("decisiones"))
    thresholds = rules["customer"]
    pending = [r for r in data.register if r.kind is RegisterKind.DECISION and r.is_open]
    overdue = [d for d in pending if d.due_date is not None and d.due_date < data.as_of]
    statuses = [_grade(len(overdue), thresholds["overdue_decisions"])]
    reasons: list[Reason] = []
    source = data.source("register")
    if overdue:
        reasons.append(
            Reason(
                plural(
                    len(overdue),
                    "decisión con la fecha límite superada",
                    "decisiones con la fecha límite superada",
                ),
                ledger.fact(
                    "Decisiones vencidas",
                    source=source,
                    detail="Decisiones",
                    value={"items": [d.item_id for d in overdue][:20]},
                ),
            )
        )
    aged = [(d.age_days(data.as_of) or 0, d) for d in pending]
    if aged:
        days, oldest = max(aged, key=lambda pair: pair[0])
        statuses.append(_grade(days, thresholds["oldest_decision_days"]))
        if days >= thresholds["oldest_decision_days"]["yellow"]:
            reasons.append(
                Reason(
                    f"«{oldest.title}» espera decisión desde hace {days} días",
                    ledger.fact(
                        "Decisión pendiente más antigua",
                        source=source,
                        detail=oldest.item_id,
                        value={"days_pending": days},
                    ),
                )
            )
    return DimensionResult(HealthDimension.CUSTOMER, _worst(statuses), tuple(reasons))


def _unreliable(
    dimension: HealthDimension, ledger: EvidenceLedger, sources: Sequence[str]
) -> DimensionResult:
    listed = fmt.join([_SHEETS[source] for source in sources])
    return _unknown(
        dimension,
        ledger,
        f"El Excel trae demasiadas filas con errores en {listed}, y con datos a medias no se "
        f"calcula. Corrígelo y vuelve a importarlo.",
    )


# Estos textos los lee quien mira el proyecto, no quien lo programa: dicen qué falta.
_SHEETS = {"project_plan": "el plan", "budget": "el presupuesto", "resources": "el equipo"}
_NO_TASKS = "Todavía no hay tareas en el plan."
_NO_REGISTER = "En este proyecto no se registran {}."


def compute_health(data: ProjectData, ledger: EvidenceLedger | None = None) -> HealthResult:
    """Calcula el Health del proyecto a partir de datos ya validados."""
    rules = load_rules()
    # `is None`, no `or`: EvidenceLedger define __len__, así que un registro
    # vacío es falsy y `ledger or EvidenceLedger()` descartaría el del llamante.
    if ledger is None:
        ledger = EvidenceLedger()

    dimensions = [
        _assess_schedule(data, rules, ledger),
        _assess_budget(data, rules, ledger),
        _assess_resources(data, rules, ledger),
        _assess_dependencies(data, rules, ledger),
        # Salen del registro del proyecto. Los Excel del contrato canónico no lo
        # incluyen (docs/08 §G): si solo hay Excel, quedan en UNKNOWN.
        _assess_scope(data, rules, ledger),
        _assess_quality(data, rules, ledger),
        _assess_customer(data, rules, ledger),
    ]

    return HealthResult(
        project_name=data.project_name,
        as_of=data.as_of,
        rules_version=rules["version"],
        overall=_aggregate(dimensions, rules),
        dimensions=tuple(dimensions),
    )


def _aggregate(dimensions: Sequence[DimensionResult], rules: dict[str, Any]) -> HealthStatus:
    """Agrega las dimensiones en un Overall.

    No es una media aritmética: una media convierte un RED en YELLOW cuando el
    resto va bien, y eso oculta justo lo que hay que ver. El Overall nunca queda
    más de un nivel por debajo de la peor dimensión (docs/05 §1).
    """
    config = rules["aggregation"]
    weights: dict[str, float] = rules["weights"]

    known = [d for d in dimensions if d.is_known]
    if not known or len(known) / len(dimensions) < (1 - config["unknown_ratio_limit"]):
        return HealthStatus.UNKNOWN

    total_weight = sum(weights.get(d.dimension.value, 0.0) for d in known)
    # Cuatro dimensiones menores conocidas no dicen cómo va un proyecto sin fechas ni dinero.
    if total_weight <= 0 or total_weight < config["min_known_weight"] * sum(weights.values()):
        return HealthStatus.UNKNOWN

    weighted = sum(
        weights.get(d.dimension.value, 0.0) * d.status.rank for d in known
    ) / total_weight

    worst = _worst([d.status for d in known])
    floor = worst.rank - config["max_levels_below_worst"]
    return HealthStatus.from_rank(max(round(weighted), floor))
