"""Formato de cifras y fechas en español.

Lo usan alertas, informes y el motor local de IA: la misma cifra se escribe igual
en todas partes.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

NBSP = "\u00a0"
_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_SYMBOLS = {"EUR": "€", "USD": "US$", "GBP": "£", "MXN": "MXN", "COP": "COP", "PEN": "S/"}


def rounded(value: float, decimals: int = 0) -> Decimal:
    """La mitad se aleja del cero: 96,5 → 97, igual que en el navegador.

    `round` y el formato de Python la llevan al par (96), y la misma cifra se leería
    distinta en la pantalla y en el informe.
    """
    return Decimal(repr(float(value))).quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP)


def number(value: float, decimals: int = 0) -> str:
    """1234,5 · 12.345 (el punto de millar solo aparece a partir de cinco cifras)."""
    text = f"{abs(rounded(value, decimals)):,f}"
    whole, _, fraction = text.partition(".")
    if len(whole.replace(",", "")) < 5:
        whole = whole.replace(",", "")
    whole = whole.replace(",", ".")
    is_zero = not (whole + fraction).strip("0.")
    sign = "-" if value < 0 and not is_zero else ""
    return f"{sign}{whole}{',' + fraction if fraction else ''}"


def _compact(value: float, decimals: int) -> str:
    """Quita los decimales que no aportan: 62,0 → 62."""
    short = rounded(value, decimals)
    return number(value, 0 if short == short.to_integral_value() else decimals)


def money(value: float, currency: str | None = "EUR") -> str:
    code = currency or "EUR"
    return f"{number(value)}{NBSP}{_SYMBOLS.get(code, code)}"


def quantity(value: float | None, unit: str, currency: str | None = "EUR") -> str:
    """Cifra con su unidad. Sin dato se escribe «sin datos», nunca un cero."""
    if value is None:
        return "sin datos"
    match unit:
        case "pct":
            return f"{_compact(value, 1)}{NBSP}%"
        case "chance":
            return chance(value)
        case "points":
            return f"{_compact(value, 1)}{NBSP}{'punto' if abs(value) == 1 else 'puntos'}"
        case "ratio":
            return number(value, 2)
        case "currency":
            return money(value, currency)
        case "hours":
            return f"{_compact(value, 0)}{NBSP}h"
        case "days":
            return f"{_compact(value, 1)}{NBSP}{'día' if abs(value) == 1 else 'días'}"
        case _:
            return _compact(value, 1)


def compact(value: float, unit: str, currency: str | None = "EUR") -> str:
    """Cifra abreviada para ejes y etiquetas: «1,2 M€», «320 mil €», «45 %»."""
    if unit not in ("currency", "hours", "count", "number") or abs(value) < 10_000:
        return quantity(value, unit, currency)
    code = currency or "EUR"
    suffix = {"currency": _SYMBOLS.get(code, code), "hours": "h"}.get(unit, "")
    if abs(value) >= 1_000_000:
        joined = "M" if suffix == "€" else f"M{NBSP}" if suffix else "M"
        return f"{_compact(value / 1_000_000, 1)}{NBSP}{joined}{suffix}"
    return f"{_compact(value / 1000, 0)}{NBSP}mil{NBSP if suffix else ''}{suffix}"


def chance(value: float | None) -> str:
    """Probabilidad en porcentaje, sin más precisión de la que tiene una simulación.

    Que ocurra en todas las muestras no lo convierte en seguro: nunca es 0 ni 100 %.
    """
    if value is None:
        return "sin datos"
    if value >= 99.5:
        return f"más del 99{NBSP}%"
    if 0 <= value < 0.5:
        return f"menos del 1{NBSP}%"
    return f"{number(value)}{NBSP}%"


def _is_percent(text: str) -> bool:
    return text.endswith("%") and text[0] in "-0123456789"


def of(text: str) -> str:
    """«del 97 %», pero «de más del 99 %» y «de 0,83»."""
    return f"del {text}" if _is_percent(text) else f"de {text}"


def to(text: str) -> str:
    """«al 97 %», pero «a más del 99 %» y «a 0,72»."""
    return f"al {text}" if _is_percent(text) else f"a {text}"


def signed(value: float, unit: str, currency: str | None = "EUR") -> str:
    text = quantity(value, unit, currency)
    return text if value <= 0 else f"+{text}"


def change(value: float, unit: str, currency: str | None = "EUR") -> str:
    """Variación. La de un porcentaje son puntos: «+3 %» podría leerse como relativa."""
    if unit == "chance":
        # Las décimas de una simulación no significan nada.
        return signed(float(rounded(value)), "points")
    return signed(value, "points" if unit == "pct" else unit, currency)


_I_SOUND = re.compile(r"[«(]?(?:i(?!on)|hi(?![aeo]))", re.IGNORECASE)


def join(items: Sequence[str]) -> str:
    """«a, b y c», con «e» delante del sonido i: «riesgos e incidencias»."""
    if len(items) < 2:
        return "".join(items)
    link = "e" if _I_SOUND.match(items[-1]) else "y"
    return f"{', '.join(items[:-1])} {link} {items[-1]}"


def lower_first(text: str) -> str:
    """Un nombre en mitad de una frase: «Coste real (AC)» → «coste real (AC)»; «SPI» no cambia."""
    return text if len(text) > 1 and text[1].isupper() else text[:1].lower() + text[1:]


def short_date(day: dt.date) -> str:
    return f"{day.day}{NBSP}{_MONTHS[day.month - 1][:3]}{NBSP}{day.year}"


def day_month(day: dt.date) -> str:
    return f"{day.day}{NBSP}{_MONTHS[day.month - 1][:3]}"


def month_year(day: dt.date) -> str:
    return f"{_MONTHS[day.month - 1][:3]}{NBSP}{day.year}"


def long_date(day: dt.date) -> str:
    return f"{day.day} de {_MONTHS[day.month - 1]} de {day.year}"


def weekday(day: dt.date) -> str:
    return _WEEKDAYS[day.weekday()]
