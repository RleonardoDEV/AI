"""Cifras de un texto, para comprobar que salen de la evidencia que cita."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from app.intelligence.evidence import Evidence

# «T-12», «ERP-01» o «P80» son nombres, no cantidades.
_CODES = re.compile(r"\b[^\W\d_]+[-_]?\d[\w-]*")
_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[.,\u00a0\u202f ]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?![\d])"
    r"(?:[\s\u00a0]*(mil|millones|millón|[kKM])\b)?"
)
_SCALES = {"mil": 1e3, "k": 1e3, "K": 1e3, "M": 1e6, "millones": 1e6, "millón": 1e6}
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


@dataclass(frozen=True, slots=True)
class Figure:
    """Número escrito en un texto, con todas las formas de leerlo."""

    text: str
    # (valor, margen por el redondeo con que se escribió)
    readings: tuple[tuple[float, float], ...]


def _readings(raw: str, scale: float) -> Iterator[tuple[float, float]]:
    """«1.250» puede ser mil doscientos cincuenta o uno y cuarto: se admiten ambas."""
    digits = re.sub(r"[.,\u00a0\u202f ]", "", raw)
    if re.fullmatch(r"\d{1,3}(?:[.,\u00a0\u202f ]\d{3})+", raw):
        yield float(digits) * scale, 0.5 * scale
    decimals = re.fullmatch(r"(.*)[.,](\d+)", raw)
    if decimals:
        whole = re.sub(r"[.,\u00a0\u202f ]", "", decimals[1])
        places = len(decimals[2])
        yield float(f"{whole}.{decimals[2]}") * scale, 0.5 * 10**-places * scale
    elif raw.isdigit():
        yield float(raw) * scale, 0.5 * scale


def figures(text: str) -> list[Figure]:
    found = []
    for match in _NUMBER.finditer(_CODES.sub(" ", _ISO_DATE.sub(_spell_date, text))):
        scale = _SCALES.get(match[2] or "", 1.0)
        found.append(Figure(match[0].strip(), tuple(_readings(match[1], scale))))
    return found


def _spell_date(match: re.Match[str]) -> str:
    return f"{int(match[3])} / {int(match[2])} / {match[1]}"


def _values(value: Any) -> Iterator[float]:
    match value:
        case bool() | None:
            return
        case int() | float():
            yield abs(float(value))
        case dt.date():
            yield from (value.day, value.month, value.year)
        case str():
            for figure in figures(value):
                yield from (reading for reading, _ in figure.readings)
        case Mapping():
            for item in value.values():
                yield from _values(item)
        case Iterable():
            items = list(value)
            yield len(items)
            for item in items:
                yield from _values(item)


def known_values(evidence: Iterable[Evidence]) -> set[float]:
    cited = list(evidence)
    values: set[float] = {float(len(cited))} if len(cited) > 1 else set()
    for item in cited:
        values.update(_values(item.summary))
        values.update(_values(item.locator))
        values.update(_values(item.value))
    return values


def unsupported(text: str, evidence: Iterable[Evidence]) -> list[str]:
    """Cifras del texto que no aparecen en ninguna evidencia citada."""
    known = known_values(evidence)
    return [
        figure.text
        for figure in figures(text)
        if not any(
            abs(value - candidate) <= margin + 1e-9
            for value, margin in figure.readings
            for candidate in known
        )
    ]
