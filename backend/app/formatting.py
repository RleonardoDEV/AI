"""Formato de cifras y fechas en español.

Lo usan alertas, informes y el motor local de IA: la misma cifra se escribe igual
en todas partes.
"""

from __future__ import annotations

import datetime as dt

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


def number(value: float, decimals: int = 0) -> str:
    """1234,5 · 12.345 (el punto de millar solo aparece a partir de cinco cifras)."""
    text = f"{abs(value):,.{decimals}f}"
    whole, _, fraction = text.partition(".")
    if len(whole.replace(",", "")) < 5:
        whole = whole.replace(",", "")
    whole = whole.replace(",", ".")
    is_zero = not (whole + fraction).strip("0.")
    sign = "-" if value < 0 and not is_zero else ""
    return f"{sign}{whole}{',' + fraction if fraction else ''}"


def _compact(value: float, decimals: int) -> str:
    """Quita los decimales que no aportan: 62,0 → 62."""
    rounded = round(value, decimals)
    return number(rounded, 0 if rounded == int(rounded) else decimals)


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


def signed(value: float, unit: str, currency: str | None = "EUR") -> str:
    text = quantity(value, unit, currency)
    return text if value <= 0 else f"+{text}"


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
