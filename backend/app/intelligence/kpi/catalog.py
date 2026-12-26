"""Catálogo de KPIs y su evaluación."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml

from app.intelligence.grading import grade
from app.intelligence.kpi.formula import Formula, evaluate, parse_formula
from app.intelligence.kpi.metrics import metric_catalog
from app.schemas.domain import ClaimType, HealthStatus

KPIS_PATH = Path(__file__).parent / "kpis.yaml"

# «chance» es un porcentaje que sale de una simulación: nunca se escribe 0 ni 100 %.
UNITS = ("pct", "chance", "points", "ratio", "currency", "hours", "days", "count", "number")
Direction = Literal["up", "down"]


@dataclass(frozen=True, slots=True)
class Kpi:
    key: str
    name: str
    category: str
    description: str
    formula: Formula
    unit: str
    direction: Direction
    target: float | None = None
    thresholds: Mapping[str, float] = field(default_factory=dict)
    # Un KPI que depende de la simulación es una predicción, no un hecho.
    claim: ClaimType = ClaimType.FACT
    is_custom: bool = False

    def status(self, value: float | None) -> HealthStatus | None:
        """None si el KPI es informativo; UNKNOWN si no hay dato."""
        if not self.thresholds:
            return None
        if value is None:
            return HealthStatus.UNKNOWN
        return grade(value, self.thresholds, lower_is_worse=self.direction == "up")


@dataclass(frozen=True, slots=True)
class KpiValue:
    kpi: Kpi
    value: float | None
    status: HealthStatus | None
    previous: float | None
    # Lo de hoy, pero solo de los proyectos que ya contaba `previous`.
    same: float | None
    # Serie semanal, de más antigua a más reciente. El último punto es el actual.
    series: tuple[tuple[str, float | None], ...]

    @property
    def delta(self) -> float | None:
        """Cuánto ha cambiado en una semana. Crear un proyecto no es ir a peor."""
        if self.same is None or self.previous is None:
            return None
        return self.same - self.previous

    @property
    def is_improving(self) -> bool | None:
        delta = self.delta
        if delta is None or abs(delta) < 1e-9:
            return None
        return delta > 0 if self.kpi.direction == "up" else delta < 0


_PREDICTIVE = frozenset(
    {"delay_probability", "milestone_delay_probability", "forecast_slip_p50", "forecast_slip_p80"}
)


def build_kpi(raw: Mapping[str, Any], *, is_custom: bool = False) -> Kpi:
    formula = parse_formula(str(raw["formula"]), metric_catalog().keys())
    predictive = bool(formula.names & _PREDICTIVE)
    return Kpi(
        key=raw["key"],
        name=raw["name"],
        category=raw.get("category") or "Personalizados",
        description=raw.get("description") or "",
        formula=formula,
        unit=raw.get("unit", "number"),
        direction=raw.get("direction", "up"),
        target=raw.get("target"),
        thresholds=raw.get("thresholds") or {},
        claim=ClaimType.PREDICTION if predictive else ClaimType.FACT,
        is_custom=is_custom,
    )


@lru_cache(maxsize=1)
def builtin_kpis() -> dict[str, Kpi]:
    raw = yaml.safe_load(KPIS_PATH.read_text(encoding="utf-8"))
    return {item["key"]: build_kpi(item) for item in raw["kpis"]}


def kpi_value(
    kpi: Kpi,
    current: Mapping[str, float | None],
    history: Sequence[tuple[str, Mapping[str, float | None]]] = (),
    same: Mapping[str, float | None] | None = None,
) -> KpiValue:
    """Valor actual con su histórico.

    El histórico se recalcula desde las métricas guardadas en cada snapshot, no
    desde un valor de KPI archivado: cambiar una fórmula cambia toda la serie.
    `same`: las métricas de hoy sin los proyectos que la última semana aún no estaban.
    """
    value = evaluate(kpi.formula, current)
    past = [(week, evaluate(kpi.formula, metrics)) for week, metrics in history]
    previous = next((v for _, v in reversed(past) if v is not None), None)
    return KpiValue(
        kpi=kpi,
        value=value,
        status=kpi.status(value),
        previous=previous,
        same=value if same is None else evaluate(kpi.formula, same),
        series=(*past, ("hoy", value)),
    )
