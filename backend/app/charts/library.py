"""Galería de gráficos y plantillas de panel, validadas al cargarse."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.charts.spec import ChartSpec

LIBRARY_PATH = Path(__file__).parent / "library.yaml"


@dataclass(frozen=True, slots=True)
class LibraryChart:
    key: str
    name: str
    category: str
    description: str
    spec: ChartSpec


@dataclass(frozen=True, slots=True)
class TemplateWidget:
    # Ancho en columnas, de 1 a 4.
    width: int
    title: str | None
    spec: ChartSpec


@dataclass(frozen=True, slots=True)
class DashboardTemplate:
    key: str
    name: str
    description: str
    widgets: tuple[TemplateWidget, ...]


@lru_cache(maxsize=1)
def _raw() -> dict[str, Any]:
    return yaml.safe_load(LIBRARY_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


@lru_cache(maxsize=1)
def chart_library() -> dict[str, LibraryChart]:
    return {
        raw["key"]: LibraryChart(
            key=raw["key"],
            name=raw["name"],
            category=raw["category"],
            description=raw["description"],
            spec=ChartSpec.model_validate({**raw["spec"], "title": raw["name"]}),
        )
        for raw in _raw()["charts"]
    }


def kpi_spec(key: str) -> ChartSpec:
    """Cifra destacada de un KPI, con su tendencia."""
    return ChartSpec.model_validate(
        {"type": "stat", "dataset": "history", "measures": [{"kpi": key}]}
    )


@lru_cache(maxsize=1)
def dashboard_templates() -> dict[str, DashboardTemplate]:
    result = {}
    for raw in _raw()["dashboards"]:
        widgets = []
        for widget in raw["widgets"]:
            chart = chart_library()[widget["chart"]] if "chart" in widget else None
            widgets.append(
                TemplateWidget(
                    width=widget["w"],
                    title=chart.name if chart else None,
                    spec=chart.spec if chart else kpi_spec(widget["kpi"]),
                )
            )
        result[raw["key"]] = DashboardTemplate(
            raw["key"], raw["name"], raw["description"], tuple(widgets)
        )
    return result
