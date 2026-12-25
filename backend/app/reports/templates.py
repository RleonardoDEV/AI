"""Plantillas de informe, validadas al cargarse."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter

from app.reports.blocks import Recipe, Scope

_PATH = Path(__file__).parent / "templates.yaml"
_RECIPE: TypeAdapter[Any] = TypeAdapter(Recipe)


@dataclass(frozen=True, slots=True)
class Section:
    """Un título, o la receta de un bloque de datos."""

    content: str | Recipe
    only: Scope | None


@dataclass(frozen=True, slots=True)
class ReportTemplate:
    key: str
    name: str
    description: str
    scopes: tuple[Scope, ...]
    audience: str
    title: str
    days: int
    sections: tuple[Section, ...]

    def for_scope(self, scope: Scope) -> list[str | Recipe]:
        return [s.content for s in self.sections if s.only in (None, scope)]

    def scope_for(self, chosen: int) -> Scope | None:
        """Alcance al elegir tantos proyectos (0 = todos). None: la plantilla no lo admite."""
        if chosen == 1 and "project" in self.scopes:
            return "project"
        return "portfolio" if "portfolio" in self.scopes else None

    def title_for(self, project: str | None) -> str:
        return self.title.format(project=project or "Cartera")[:200]


def _section(raw: dict[str, Any]) -> Section:
    only = raw.pop("only", None)
    if raw["kind"] == "heading":
        return Section(raw["text"], only)
    return Section(_RECIPE.validate_python(raw), only)


@lru_cache(maxsize=1)
def report_templates() -> dict[str, ReportTemplate]:
    return {
        raw["key"]: ReportTemplate(
            key=raw["key"],
            name=raw["name"],
            description=raw["description"],
            scopes=tuple(raw["scope"]),
            audience=raw["audience"],
            title=raw["title"],
            days=raw["days"],
            sections=tuple(_section(dict(b)) for b in raw["blocks"]),
        )
        for raw in yaml.safe_load(_PATH.read_text(encoding="utf-8"))
    }
