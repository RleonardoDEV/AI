"""Early Warning: detección de tendencia sobre los snapshots semanales.

No usa el LLM. Este módulo decide si hay señal; el gobierno de las alertas
(deduplicación, cooldown, silenciado) vive en `app.services.alerts`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml

from app.intelligence.kpi.formula import Formula, evaluate, parse_formula
from app.intelligence.kpi.metrics import metric_catalog

RULES_PATH = Path(__file__).parent / "rules.yaml"

MetricValues = Mapping[str, float | None]


class Severity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"

    @property
    def rank(self) -> int:
        return ("INFO", "WARNING", "CRITICAL").index(self.value)


@dataclass(frozen=True, slots=True)
class WarningRule:
    id: str
    title: str
    label: str
    formula: Formula
    unit: str
    direction: Literal["up", "down"]
    min_change: float
    min_level: float
    bands: Mapping[str, float]
    related: tuple[str, ...]

    @property
    def sign(self) -> int:
        """+1 si el valor empeora al subir; -1 si empeora al bajar."""
        return 1 if self.direction == "down" else -1

    def severity(self, level: float) -> Severity:
        value = level * self.sign
        if value >= self.bands["critical"] * self.sign:
            return Severity.CRITICAL
        if value >= self.bands["warning"] * self.sign:
            return Severity.WARNING
        return Severity.INFO


@dataclass(frozen=True, slots=True)
class Contributor:
    metric: str
    label: str
    unit: str
    before: float
    now: float


@dataclass(frozen=True, slots=True)
class WarningSignal:
    rule: WarningRule
    severity: Severity
    # (semana, valor), de más antigua a más reciente.
    series: tuple[tuple[str, float], ...]
    slope: float
    ewma: float
    contributors: tuple[Contributor, ...]

    @property
    def change(self) -> float:
        return self.series[-1][1] - self.series[0][1]


@lru_cache(maxsize=1)
def load_config(path: Path = RULES_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


@lru_cache(maxsize=1)
def warning_rules() -> tuple[WarningRule, ...]:
    known = metric_catalog().keys()
    return tuple(
        WarningRule(
            id=raw["id"],
            title=raw["title"],
            label=raw["label"],
            formula=parse_formula(raw["formula"], known),
            unit=raw["unit"],
            direction=raw["direction"],
            min_change=raw["min_change"],
            min_level=raw["min_level"],
            bands=raw["bands"],
            related=tuple(raw.get("related", ())),
        )
        for raw in load_config()["rules"]
    )


def _ewma(values: Sequence[float], alpha: float) -> list[float]:
    smoothed = [values[0]]
    for value in values[1:]:
        smoothed.append(alpha * value + (1 - alpha) * smoothed[-1])
    return smoothed


def evaluate_rule(
    rule: WarningRule, points: Sequence[tuple[str, MetricValues]]
) -> WarningSignal | None:
    config = load_config()
    window = int(config["window"])
    recent = list(points)[-window:]
    if len(recent) < window:
        return None
    values = [evaluate(rule.formula, metrics) for _, metrics in recent]
    if any(v is None for v in values):
        return None
    levels = [float(v) for v in values if v is not None]

    # `worse` es siempre creciente cuando la situación empeora.
    worse = [v * rule.sign for v in levels]
    steps = np.diff(worse)
    slope = float(np.polyfit(np.arange(window), worse, 1)[0])
    ewma = _ewma(worse, float(config["ewma_alpha"]))

    # Una semana plana no rompe la tendencia; dos ya no son una tendencia.
    is_sustained = bool(np.all(steps >= 0) and np.sum(steps > 0) >= window - 2)
    if not is_sustained or slope <= 0 or ewma[-1] <= ewma[-2]:
        return None
    if worse[-1] - worse[0] < rule.min_change - 1e-9:
        return None
    if worse[-1] < rule.min_level * rule.sign - 1e-9:
        return None

    catalog = metric_catalog()
    first, last = recent[0][1], recent[-1][1]
    contributors = []
    for key in rule.related:
        before, now = first.get(key), last.get(key)
        if before is not None and now is not None and now != before:
            contributors.append(
                Contributor(key, catalog[key].label, catalog[key].unit, before, now)
            )
    return WarningSignal(
        rule=rule,
        severity=rule.severity(levels[-1]),
        series=tuple((week, v) for (week, _), v in zip(recent, levels, strict=True)),
        slope=round(slope * rule.sign, 4),
        ewma=round(ewma[-1] * rule.sign, 4),
        contributors=tuple(contributors),
    )


def detect_warnings(points: Sequence[tuple[str, MetricValues]]) -> tuple[WarningSignal, ...]:
    """Señales activas, de más a menos grave."""
    signals = [s for rule in warning_rules() if (s := evaluate_rule(rule, points)) is not None]
    return tuple(sorted(signals, key=lambda s: -s.severity.rank))
