"""Clasificación de un valor en la escala de Health.

La usan el motor de Health y los KPIs: el mismo número no puede ser amarillo en
una pantalla y naranja en otra.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.schemas.domain import HealthStatus


def grade(
    value: float, thresholds: Mapping[str, float], *, lower_is_worse: bool = False
) -> HealthStatus:
    """Clasifica un valor según los tres umbrales de la regla."""
    yellow, orange, red = thresholds["yellow"], thresholds["orange"], thresholds["red"]
    if lower_is_worse:
        if value <= red:
            return HealthStatus.RED
        if value <= orange:
            return HealthStatus.ORANGE
        if value <= yellow:
            return HealthStatus.YELLOW
        return HealthStatus.GREEN
    if value >= red:
        return HealthStatus.RED
    if value >= orange:
        return HealthStatus.ORANGE
    if value >= yellow:
        return HealthStatus.YELLOW
    return HealthStatus.GREEN


def plural(count: int, singular: str, several: str) -> str:
    return f"{count} {singular if count == 1 else several}"
