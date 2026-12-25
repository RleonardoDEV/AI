"""Colores y tipografía de los informes.

Los colores de los gráficos son los mismos que en la web y están comprobados para
quien no distingue bien los colores. Verde, amarillo, naranja y rojo se reservan
para los estados y siempre van con su icono y su texto.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONTS = Path(__file__).parent / "fonts"

TEXT, STRONG, DISPLAY, FIGURES = (
    "Archivo-Regular",
    "Archivo-SemiBold",
    "Archivo-Display",
    "Archivo-Tabular",
)


def rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _luminance(color: str) -> float:
    def linear(channel: int) -> float:
        value = channel / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(c) for c in rgb(color))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(one: str, other: str) -> float:
    low, high = sorted((_luminance(one), _luminance(other)))
    return (high + 0.05) / (low + 0.05)


def on(color: str) -> str:
    """De las dos tintas, la que mejor se lee encima de un relleno."""
    return max(("#ffffff", "#0b0b0b"), key=lambda ink: _contrast(ink, color))


# Rellenos sobre los que puede ir texto.
_FILLS = (
    *(f"series-{i}" for i in range(8)),
    *("good", "warning", "serious", "critical", "info", "muted", "low", "mid", "high"),
)


def _palette(colors: dict[str, str], ramp: tuple[str, ...]) -> dict[str, str]:
    """Añade la escala de calor y, para cada relleno, la tinta que se lee encima."""
    heat = {f"heat-{i}": color for i, color in enumerate(ramp)}
    inks = {f"on-{name}": on(colors[name]) for name in _FILLS}
    return colors | heat | inks | {f"on-{name}": on(color) for name, color in heat.items()}


_LIGHT = {
    "surface": "#ffffff",
    "sunken": "#f4f6f6",
    "ink": "#191919",
    "ink-2": "#5e6466",
    "grid": "#e7e7e7",
    "axis": "#c2c2c2",
    "accent": "#0d5c75",
    "series-0": "#257de0",
    "series-1": "#f47230",
    "series-2": "#00b894",
    "series-3": "#f2a600",
    "series-4": "#ee7fac",
    "series-5": "#008a17",
    "series-6": "#6a4ce2",
    "series-7": "#ec4647",
    "good": "#0aac23",
    "warning": "#fbb315",
    "serious": "#f18a59",
    "critical": "#d93a3b",
    "info": "#257de0",
    "muted": "#c2c2c2",
    "low": "#9dc8f7",
    "mid": "#338ced",
    "high": "#0f4a96",
}
_DARK = _LIGHT | {
    "surface": "#191919",
    "sunken": "#242626",
    "ink": "#efefef",
    "ink-2": "#a3a8a9",
    "grid": "#303030",
    "axis": "#474747",
    "accent": "#62b9d3",
    "series-0": "#338ced",
    "series-1": "#e76624",
    "series-2": "#00a888",
    "series-3": "#d28e05",
    "series-4": "#e24d8b",
    "series-5": "#0aac23",
    "series-6": "#9887ef",
    "series-7": "#eb6263",
    "info": "#338ced",
    "muted": "#5a5f60",
    "low": "#1757ac",
    "mid": "#338ced",
    "high": "#9dc8f7",
}
# Escala de calor: un solo tono. En fondo oscuro va al revés, para que lo que menos
# cuenta sea siempre lo que menos destaca.
_HEAT = (
    "#cce3fd",
    "#b6d5f8",
    "#9dc8f7",
    "#84b9f3",
    "#6aabf1",
    "#519ced",
    "#338ced",
    "#257de0",
    "#2370cd",
    "#1b64be",
)
_HEAT_DARK = (
    "#0e3d7e",
    "#0f4a96",
    "#1757ac",
    "#1b64be",
    "#2370cd",
    "#257de0",
    "#338ced",
    "#519ced",
    "#6aabf1",
    "#84b9f3",
)
HEAT_STEPS = len(_HEAT)
LIGHT = _palette(_LIGHT, _HEAT)
DARK = _palette(_DARK, _HEAT_DARK)


@lru_cache
def load_fonts() -> None:
    """Las registra una vez. Sirven para el PDF y para medir texto en cualquier formato."""
    for name in (TEXT, STRONG, DISPLAY, FIGURES):
        pdfmetrics.registerFont(TTFont(name, FONTS / f"{name}.ttf"))


def text_width(text: str, size: float, face: str = TEXT) -> float:
    load_fonts()
    return float(pdfmetrics.stringWidth(text, face, size))


def shorten(text: str, width: float, size: float, face: str = TEXT) -> str:
    """Recorta con puntos suspensivos lo que no cabe."""
    if text_width(text, size, face) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if text_width(text[:middle].rstrip() + "…", size, face) <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip(" ,.;:·") + "…"
