"""Fechas, periodos y cantidades escritos en español corriente.

Trabaja sobre texto ya normalizado: en minúsculas y sin acentos.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "enero ene",
            "febrero feb",
            "marzo mar",
            "abril abr",
            "mayo may",
            "junio jun",
            "julio jul",
            "agosto ago",
            "septiembre setiembre sep",
            "octubre oct",
            "noviembre nov",
            "diciembre dic",
        ),
        start=1,
    )
    for name in names.split()
}
_WEEKDAYS = {
    "lunes": 0,
    "martes": 1,
    "miercoles": 2,
    "jueves": 3,
    "viernes": 4,
    "sabado": 5,
    "domingo": 6,
}
_WORDS = {
    "un": 1,
    "una": 1,
    "uno": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "doce": 12,
    "quince": 15,
    "veinte": 20,
    "treinta": 30,
}
# Palabras que solo dicen cuándo.
CALENDAR_WORDS = frozenset(
    {*_MONTHS, *_WEEKDAYS, "hoy", "manana", "dias", "semana", "semanas", "mes", "meses"}
    | {"proximo", "proxima", "viene", "fin", "finales"}
)
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_COUNT = rf"(\d+(?:[.,]\d+)?|{'|'.join(_WORDS)})"
_UNIT = r"(dias?|semanas?|mes(?:es)?)"

# Con guion hace falta el año: «3-4 semanas» no es el 3 de abril.
_NUMERIC = re.compile(
    r"(?<![\d/])(?!24/7\b)(\d{1,2})(?:/(\d{1,2})(?:/(\d{2,4}))?|-(\d{1,2})-(\d{2,4}))(?![\d/])"
)
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NAMED = re.compile(rf"\b(\d{{1,2}})\s*(?:de\s+)?({_MONTH})\b(?:\s*(?:de|del)?\s*(\d{{4}}))?")
_RELATIVE = re.compile(rf"\b(?:en|dentro de)\s+{_COUNT}\s+{_UNIT}\b")
_WEEKDAY = re.compile(
    rf"\b(?:el|del|al|este|proximo)\s+(?:proximo\s+)?({'|'.join(_WEEKDAYS)})\b(\s+pasado\b)?"
)
_RANGE = re.compile(
    rf"\bdel?\s+(\d{{1,2}})(?:\s+de)?(?:\s+({_MONTH}))?\s+al?\s+(\d{{1,2}})\s+(?:de\s+)?({_MONTH})\b"
)


# Plazos que no señalan un día: se avisa en vez de elegir uno.
VAGUE = re.compile(
    rf"\b(?:a (?:mediados|principios|primeros) de (?:mes|ano|{_MONTH})|"
    rf"(?:en )?la (?:primera|segunda|tercera|cuarta|ultima) (?:semana|quincena) de (?:{_MONTH})|"
    rf"(?:en|durante|a lo largo de) (?:el mes de )?(?:{_MONTH})|"
    r"(?:el )?(?:proximo mes|mes que viene)|(?:esta|en la misma) semana|este mes|"
    r"lo antes posible|cuanto antes|en breve)\b"
)


def number(text: str) -> float:
    if text in _WORDS:
        return float(_WORDS[text])
    # En «12.000» el punto separa los miles; en «7.5», los decimales.
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", text):
        text = text.replace(".", "")
    return float(text.replace(",", "."))


def _build(day: int, month: int, year: int | None, today: dt.date) -> dt.date | None:
    """Sin año, la próxima vez que caiga esa fecha."""
    try:
        if year is not None:
            return dt.date(year + 2000 if year < 100 else year, month, day)
        found = dt.date(today.year, month, day)
        # Alguien que dice «el 15 de enero» en diciembre habla del que viene.
        return (
            found if found >= today - dt.timedelta(days=60) else found.replace(year=today.year + 1)
        )
    except ValueError:
        return None


def _month_end(day: dt.date) -> dt.date:
    following = (day.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
    return following - dt.timedelta(days=1)


def _found(text: str, today: dt.date) -> Iterator[tuple[re.Match[str], dt.date | None]]:
    for m in _ISO.finditer(text):
        yield m, _build(int(m[3]), int(m[2]), int(m[1]), today)
    for m in _NUMERIC.finditer(_ISO.sub(lambda m: " " * len(m[0]), text)):
        month, year = m[2] or m[4], m[3] or m[5]
        yield m, _build(int(m[1]), int(month), int(year) if year else None, today)
    for m in _NAMED.finditer(text):
        yield m, _build(int(m[1]), _MONTHS[m[2]], int(m[3]) if m[3] else None, today)
    for m in _RELATIVE.finditer(text):
        yield m, today + dt.timedelta(days=_natural_days(m[1], m[2]))
    for m in _WEEKDAY.finditer(text):
        ahead = (_WEEKDAYS[m[1]] - today.weekday()) % 7 or 7
        yield m, today + dt.timedelta(days=ahead - 7 if m[2] else ahead)
    for m in re.finditer(r"\bpasado manana\b", text):
        yield m, today + dt.timedelta(days=2)
    for m in re.finditer(r"(?<!pasado )(?<!la )\bmanana\b", text):
        yield m, today + dt.timedelta(days=1)
    for m in re.finditer(r"\bhoy\b", text):
        yield m, today
    for m in re.finditer(r"\b(?:semana que viene|proxima semana)\b", text):
        yield m, today + dt.timedelta(days=7 - today.weekday())
    for m in re.finditer(rf"\b(?:fin|finales|final) de (mes|ano|{_MONTH})\b", text):
        if m[1] == "ano":
            yield m, dt.date(today.year, 12, 31)
            continue
        month = today if m[1] == "mes" else _build(1, _MONTHS[m[1]], None, today)
        yield m, _month_end(month) if month else None


def _natural_days(count: str, unit: str) -> int:
    scale = 1 if unit.startswith("dia") else 7 if unit.startswith("semana") else 30
    return round(number(count) * scale)


def dated(text: str, today: dt.date) -> list[tuple[int, int, dt.date]]:
    """(principio, final, fecha) de cada fecha del texto, en orden."""
    return sorted((m.start(), m.end(), d) for m, d in _found(text, today) if d is not None)


def dates(text: str, today: dt.date) -> list[dt.date]:
    """Fechas del texto, en el orden en que aparecen."""
    return list(dict.fromkeys(d for _, _, d in dated(text, today)))


def duration(text: str) -> int | None:
    """Días naturales de «dos semanas» o «10 días»."""
    match = re.search(rf"\b{_COUNT}\s+{_UNIT}\b", text)
    return _natural_days(match[1], match[2]) if match else None


def workdays(text: str) -> int | None:
    """Días laborables: una semana son cinco."""
    match = re.search(rf"\b{_COUNT}\s+{_UNIT}\b", text)
    if match is None:
        return None
    scale = 1 if match[2].startswith("dia") else 5 if match[2].startswith("semana") else 21
    return max(1, round(number(match[1]) * scale))


def percent(text: str) -> float | None:
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:%|por ciento)", text)
    return number(match[1]) if match else None


def period(text: str, today: dt.date) -> tuple[dt.date, dt.date] | None:
    """Tramo de fechas: «del 11 al 22 de enero», «en febrero», «dos semanas»."""
    ranged = _RANGE.search(text)
    if ranged:
        end = _build(int(ranged[3]), _MONTHS[ranged[4]], None, today)
        start = _build(int(ranged[1]), _MONTHS[ranged[2] or ranged[4]], None, today)
        if start and end:
            return (start, end) if start <= end else (start.replace(year=start.year - 1), end)
    found = dates(text, today)
    # «En 3 días» es un momento, no un tramo de tres días.
    length = duration(_RELATIVE.sub(" ", text))
    if len(found) >= 2:
        return min(found[:2]), max(found[:2])
    if re.search(r"\b(?:semana que viene|proxima semana)\b", text):
        monday = today + dt.timedelta(days=7 - today.weekday())
        return monday, monday + dt.timedelta(days=(length or 5) - 1 if length else 4)
    month = re.search(rf"\ben ({_MONTH})\b", text)
    if month and not found:
        start = _build(1, _MONTHS[month[1]], None, today)
        if start:
            return max(start, today), _month_end(start)
    if found and length:
        return found[0], found[0] + dt.timedelta(days=length - 1)
    if found and re.search(r"\bhasta\b", text):
        return today, found[0]
    if length:
        return today, today + dt.timedelta(days=length - 1)
    return (found[0], found[0]) if found else None
