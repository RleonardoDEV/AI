"""Iconos dibujados: ni una fuente ni una imagen de por medio.

Cada estado tiene una forma distinta además de un color, para que se distinga
impreso en blanco y negro o por quien confunde el verde y el rojo.
"""

from __future__ import annotations

from app.reports.scene import Area, Box, Dot, Line, Point, Scene
from app.schemas.domain import HealthStatus

_DARK, _WHITE = "#191919", "#ffffff"

# Tono con el que un gráfico señala un estado.
TONES = {
    "good": HealthStatus.GREEN,
    "warning": HealthStatus.YELLOW,
    "serious": HealthStatus.ORANGE,
    "critical": HealthStatus.RED,
}


def status_icon(status: HealthStatus, size: float = 16) -> Scene:
    k = size / 16
    scene = Scene(size, size)

    def shape(points: tuple[Point, ...], fill: str) -> None:
        outline = tuple((x * k, y * k) for x, y in points)
        # El trazo del mismo color redondea las esquinas.
        scene.add(Area(outline, fill), Line((*outline, outline[0]), fill, 1.8 * k))

    def stroke(points: tuple[Point, ...], color: str) -> None:
        scene.add(Line(tuple((x * k, y * k) for x, y in points), color, 1.9 * k))

    match status:
        case HealthStatus.GREEN:
            scene.add(Dot(8 * k, 8 * k, 8 * k, "good"))
            stroke(((4.6, 8.4), (7, 10.8), (11.4, 5.6)), _WHITE)
        case HealthStatus.YELLOW:
            shape(((8, 1.6), (14.9, 14), (1.1, 14)), "warning")
            stroke(((8, 6), (8, 9.6)), _DARK)
            scene.add(Dot(8 * k, 12 * k, 1.1 * k, _DARK))
        case HealthStatus.ORANGE:
            shape(((8, 0.9), (15.1, 8), (8, 15.1), (0.9, 8)), "serious")
            stroke(((8, 4.4), (8, 8.6)), _DARK)
            scene.add(Dot(8 * k, 11.4 * k, 1.1 * k, _DARK))
        case HealthStatus.RED:
            a, b = 5.05, 10.95
            shape(
                (
                    (a, 0.9),
                    (b, 0.9),
                    (15.1, a),
                    (15.1, b),
                    (b, 15.1),
                    (a, 15.1),
                    (0.9, b),
                    (0.9, a),
                ),
                "critical",
            )
            stroke(((5.4, 5.4), (10.6, 10.6)), _WHITE)
            stroke(((10.6, 5.4), (5.4, 10.6)), _WHITE)
        case HealthStatus.UNKNOWN:
            scene.add(Dot(8 * k, 8 * k, 7.6 * k, "axis"), Dot(8 * k, 8 * k, 6 * k, "surface"))
            stroke(((5.4, 8), (10.6, 8)), "ink-2")
    return scene


def arrow(is_up: bool, color: str, size: float = 8) -> Scene:
    scene = Scene(size, size)
    low, high = size * 0.88, size * 0.12
    base, tip = (low, high) if is_up else (high, low)
    scene.add(Area(((0, base), (size, base), (size / 2, tip)), color))
    return scene


def brand_mark(size: float = 24, color: str = "accent", light: str | None = None) -> Scene:
    """Una torre vigía que también es un gráfico: tres pisos y su faro."""
    k = size / 24
    scene = Scene(size, size)
    scene.add(Dot(12 * k, 3.4 * k, 2.6 * k, light or color))
    for x, y, w in ((7.75, 8, 8.5), (4.75, 13.2, 14.5), (1.75, 18.4, 20.5)):
        scene.add(Box(x * k, y * k, w * k, 3.8 * k, color, 1.9 * k))
    return scene
