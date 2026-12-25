"""Dibujo sin formato de salida: rectángulos, líneas y textos en un lienzo.

Cada gráfico se dibuja una sola vez. El PDF, el HTML y la imagen del documento de
Word traducen después estas piezas, así que siempre se ven igual.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.reports.theme import TEXT

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Box:
    x: float
    y: float
    w: float
    h: float
    fill: str
    radius: float = 0
    # Esquinas redondeadas: arriba izquierda, arriba derecha, abajo derecha, abajo izquierda.
    corners: tuple[bool, bool, bool, bool] = (True, True, True, True)


@dataclass(frozen=True, slots=True)
class Line:
    points: tuple[Point, ...]
    stroke: str
    width: float = 1
    dash: tuple[float, float] | None = None


@dataclass(frozen=True, slots=True)
class Area:
    points: tuple[Point, ...]
    fill: str
    opacity: float = 1


@dataclass(frozen=True, slots=True)
class Dot:
    x: float
    y: float
    r: float
    fill: str
    # Anillo del color del fondo, para que se distinga donde se cruzan las líneas.
    ring: float = 0


@dataclass(frozen=True, slots=True)
class Label:
    x: float
    # Línea base del texto.
    y: float
    text: str
    size: float = 12
    fill: str = "ink-2"
    anchor: Literal["start", "middle", "end"] = "start"
    face: str = TEXT


Item = Box | Line | Area | Dot | Label


@dataclass(slots=True)
class Scene:
    """Los colores son nombres de `theme`, o un hexadecimal si no dependen del tema."""

    width: float
    height: float
    items: list[Item] = field(default_factory=list)

    def add(self, *items: Item) -> None:
        self.items.extend(items)

    def place(self, other: Scene, x: float, y: float) -> None:
        """Copia otro dibujo dentro de este."""
        for item in other.items:
            self.items.append(_moved(item, x, y))


def _shift(points: Sequence[Point], dx: float, dy: float) -> tuple[Point, ...]:
    return tuple((x + dx, y + dy) for x, y in points)


def _moved(item: Item, dx: float, dy: float) -> Item:
    match item:
        case Box():
            return Box(
                item.x + dx, item.y + dy, item.w, item.h, item.fill, item.radius, item.corners
            )
        case Line():
            return Line(_shift(item.points, dx, dy), item.stroke, item.width, item.dash)
        case Area():
            return Area(_shift(item.points, dx, dy), item.fill, item.opacity)
        case Dot():
            return Dot(item.x + dx, item.y + dy, item.r, item.fill, item.ring)
        case Label():
            return Label(
                item.x + dx, item.y + dy, item.text, item.size, item.fill, item.anchor, item.face
            )
