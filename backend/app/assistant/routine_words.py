"""«Avísame cuando una tarea lleve 5 días bloqueada»: de una frase a una rutina.

Hacen falta las dos partes, cuándo y qué. Si falta alguna, no es una rutina.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.assistant import spanish
from app.intelligence.rag.search import normalize

_DAYS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
_DAY = "|".join(_DAYS)
_NUMBER = r"\d+(?:[.,]\d+)?"

# ── Por calendario ──────────────────────────────────────────────────────────
_LAST_DAY = (
    r"(?:el |cada )?ultimo dia(?: laborable| habil)? (?:del|de cada|de) mes|"
    r"(?:a |cada )?(?:fin|final|finales) de (?:cada )?mes"
)
_MONTH_DAY = r"(?:el )?(?:dia )?(\d{1,2}) de (?:cada|todos los) mes(?:es)?\b|cada dia (\d{1,2})\b"
_FIRST_DAY = r"(?:el |cada )?primer(?:o)? (?:dia )?(?:laborable )?de(?: cada)? mes"
_MONTHLY = r"cada mes|todos los meses|mensualmente|una vez al mes"
_WEEKDAY = rf"(?:cada|todos los|(?<!de )los) ({_DAY}|sabados|domingos)"
_WEEKLY = r"cada semana|todas las semanas|semanalmente|una vez (?:a la|por) semana"
_DAILY = (
    r"cada (?:dia|manana|tarde)(?! \d)|todos los dias|todas las (?:mananas|tardes)|"
    r"a diario|diariamente"
)
_TIME = (
    r"(?:a|sobre) las? (\d{1,2})(?:[:.](\d{2})| y (media|cuarto))?(?: ?h(?:oras)?)?"
    r"(?: (?:de|por) la (manana|tarde|noche))?|a (mediodia)"
)

_PART_OF_DAY = r"(?:por|de) la (?:manana|tarde)|a (?:primera|ultima) hora"
# Lo que se puede pedir y una rutina no sabe hacer.
_UNSUPPORTED = re.compile(
    r"\bcada (?:dos|tres|cuatro|seis|\d+) (?:dias|semanas|meses|horas)\b|\bcada hora\b|"
    r"\b(?:cada|todas las) quincenas?\b|\bquincenal(?:mente)?\b|\bcada (?:trimestre|ano)\b|"
    r"\btrimestralmente\b"
)


def _hour(match: re.Match[str]) -> str:
    hour_text, minutes, fraction, part, noon = match.groups()
    if noon:
        return "12:00"
    hour = int(hour_text)
    # «A las 5» en el trabajo es por la tarde; «a las 8», por la mañana.
    if hour < 12 and (part in ("tarde", "noche") or (part is None and hour < 7)):
        hour += 12
    minute = int(minutes or {"media": 30, "cuarto": 15}.get(fraction or "", 0))
    return f"{hour % 24:02d}:{min(minute, 59):02d}"


def _calendar(text: str) -> tuple[dict[str, Any], str] | None:
    """(cuándo, el resto de la frase)."""
    found: re.Match[str] | None
    trigger: dict[str, Any]
    if found := re.search(rf"\b(?:{_LAST_DAY})\b", text):
        trigger = {"every": "month", "day": 0}
    elif found := re.search(rf"\b(?:{_MONTH_DAY})", text):
        trigger = {"every": "month", "day": max(1, min(28, int(found[1] or found[2])))}
    elif found := re.search(rf"\b(?:{_FIRST_DAY}|{_MONTHLY})\b", text):
        trigger = {"every": "month", "day": 1}
    elif found := re.search(rf"\b(?:{_WEEKDAY})\b", text):
        trigger = {"every": "week", "weekday": _DAYS.index(re.sub(r"dos$|gos$", _one, found[1]))}
    elif found := re.search(rf"\b(?:{_WEEKLY})\b", text):
        trigger = {"every": "week", "weekday": 0}
    elif found := re.search(rf"\b(?:{_DAILY})\b", text):
        trigger = {"every": "day"}
        if "tarde" in found[0]:
            trigger["at"] = "16:00"
    else:
        return None
    rest = _without(text, found)
    if moment := re.search(rf"\b(?:{_TIME})\b", rest):
        trigger["at"] = _hour(moment)
        rest = _without(rest, moment)
    elif moment := re.search(rf"\b(?:{_PART_OF_DAY})\b", rest):
        trigger["at"] = "16:00" if "tarde" in moment[0] or "ultima" in moment[0] else "08:00"
        rest = _without(rest, moment)
    return {"kind": "calendar", **trigger}, rest


def _one(plural: re.Match[str]) -> str:
    return plural[0][:-1]


def _without(text: str, match: re.Match[str]) -> str:
    """La misma longitud, para poder volver al texto original."""
    return text[: match.start()] + " " * len(match[0]) + text[match.end() :]


# ── Al cumplirse algo ───────────────────────────────────────────────────────
_WHEN = re.compile(r"\b(?:cuando|en cuanto|cada vez que|siempre que|si)\b|\bantes de que\b")
_BLOCKED = r"bloque\w+|parad[oa]s?|atascad[oa]s?|estancad[oa]s?"
_LATE = r"vencid[oa]s?|atrasad[oa]s?|retrasad[oa]s?|se (?:retras|atras|pas)\w+|fuera de plazo"
_DUE = r"venc\w+|venz\w+|caduc\w+|se cumpl\w+ (?:el|su) plazo"
_LEVELS = (
    ("RED", r"rojo|critic[oa]s?|muy mal"),
    ("YELLOW", r"amarillo|a vigilar"),
    ("ORANGE", r"naranja|en riesgo|empeor\w+|mal"),
)
# «El portal pase a rojo», «se ponga en riesgo», «vaya mal»: el nivel, dicho de un proyecto.
_BECOMES = r"(?:pas|cambi|baj|lleg)\w* a(?: estar)?|este|esta|se pon\w+|va|vaya|entr\w+"
_WORSENS = (
    ("YELLOW", r"(?:deje|deja) de (?:ir|estar) (?:bien|en verde)|no (?:va|vaya|este|esta) bien"),
    ("ORANGE", r"empeor\w+"),
)
_NOT_THE_PROJECT = (
    r"tareas?|hitos?|riesgos|(?:un|el|algun) riesgo|incidencias?|decision\w*|objetivos?"
)
_BELOW = r"baj\w+|cai\w+|cae\w*|por debajo|menor|inferior|menos de"
_ABOVE = r"sub\w+|super\w+|pas\w+|por encima|mayor|exced\w+|mas de|lleg\w+|rebas\w+"


def _has(pattern: str, text: str) -> bool:
    return re.search(rf"\b(?:{pattern})\b", text) is not None


def _days(text: str, default: int) -> int:
    days = spanish.duration(text)
    if days is None:
        return default
    # «Más de 5 días» no incluye el quinto.
    return min(90, days + (1 if _has(r"mas de", text) else 0))


def _level(text: str) -> str | None:
    """A qué estado llega el proyecto del que se habla."""
    if _has(_NOT_THE_PROJECT, text):
        return None
    for level, pattern in _WORSENS:
        if _has(pattern, text):
            return level
    for level, pattern in _LEVELS:
        if _has(rf"(?:{_BECOMES})(?: en)? (?:{pattern})", text):
            return level
    return None


def _condition(
    text: str, find_kpi: Callable[[str], str | None], *, has_project: bool
) -> dict[str, Any] | None:
    # «Una tarea lleva más de 5 días» habla de esa tarea, no de cuántas hay.
    is_single = _has(r"(?:una|alguna|cualquier|la|mi|su) (?:tarea|decision)|algo", text)
    if not is_single and (kpi := find_kpi(text)):
        for op, pattern in (("below", _BELOW), ("above", _ABOVE)):
            if crossed := re.search(rf"\b(?:{pattern})\b\D*({_NUMBER})", text):
                value = spanish.number(crossed[1])
                return {"kind": "kpi", "kpi": kpi, "op": op, "value": value}
    if _has(r"decision\w*", text) and _has(rf"{_LATE}|{_DUE}|sin tomar|pendientes?", text):
        return {"kind": "undecided", "days": max(1, _days(text, 1))}
    if _has(r"tareas?|algo|alguien|hitos?", text) or not _has(r"proyectos?|estado|salud", text):
        if _has(_BLOCKED, text):
            return {"kind": "blocked", "days": _days(text, 0)}
        if _has(_LATE, text):
            return {"kind": "overdue", "days": max(1, _days(text, 1))}
        if _has(_DUE, text):
            is_ahead = _has(r"antes|falten?|queden?|dentro de|en \w+ dias?|a punto|vayan? a", text)
            kind, default = ("due", 2) if is_ahead else ("overdue", 1)
            return {"kind": kind, "days": _days(text, default)}
    if _has(r"proyectos?|estado|salud|cartera", text):
        for level, pattern in _LEVELS:
            if _has(pattern, text):
                return {"kind": "health", "level": level}
    if has_project and (reached := _level(text)):
        return {"kind": "health", "level": reached}
    return None


# ── Qué hacer ───────────────────────────────────────────────────────────────
_NOTIFY = re.compile(
    r"\b(?:avis(?:a|ar|ame|arme|anos|ad|adme|es|en)|recuerd(?:a|ame|anos|ales|ale|alo|en)|"
    r"recordar(?:me|nos|les|le)?|"
    r"notific(?:a|ame|ar|arme|anos)|alert(?:a|ame|ar|arme)|dime|"
    r"(?:manda|envia|pon)(?:me|nos|r|rme|les)? (?:un )?(?:aviso|recordatorio|mensaje)s?)\b"
)
_REPORT = re.compile(
    r"\b(?:cre|gener|prepar|envi|mand|hac|haz|quier|necesit|program|redact)\w*\b.*?"
    r"\b(?:informe|reporte|presentacion|resumen)\b"
)
_TASK = re.compile(
    r"\b(?:crea|crear|creame|anade|anadir|anademe|agrega|agregar|apunta|pon)\s+"
    r"(?:una |la )?(?:nueva )?tarea\b"
)
_TO = (
    (
        "team",
        r"(?:a|para) (?:todo )?el equipo|al equipo|a todos|a todo el mundo|"
        r"al resto(?: del equipo)?",
    ),
    (
        "owner",
        r"a (?:su|sus|cada|los|las|el|la) responsables?|al responsable(?! del proyecto)|"
        r"a quien (?:la|las|lo|los)? ?(?:teng|llev|corresponda)\w*",
    ),
    (
        "lead",
        r"al (?:jefe|director|responsable)(?: (?:del|de) proyecto)?|a la (?:jefa|directora)"
        r"(?: (?:del|de) proyecto)?|a quien(?:es)? (?:dirig|llev)\w* (?:el|cada|los) proyectos?",
    ),
)


def _audience(text: str) -> tuple[str, str]:
    """(a quién, el resto de la frase)."""
    for key, pattern in _TO:
        if found := re.search(rf"\b(?:{pattern})\b", text):
            return key, _without(text, found)
    return "me", text


_LEAD_IN = re.compile(
    r"^(?:(?:por favor|oye|hola)\b,? ?)?"
    r"(?:(?:y|de que|de|que|para que|para|a|en el proyecto)\s+)*",
    re.IGNORECASE,
)


def _message(raw: str, text: str) -> str | None:
    """Lo que queda de la frase al quitar cuándo, a quién y el verbo."""
    if quoted := _quoted(raw):
        return quoted
    kept = "".join(a if b != " " else " " for a, b in zip(raw, text, strict=True))
    kept = " ".join(kept.split()).strip(" ,.;:!¡¿?")
    kept = _LEAD_IN.sub("", kept).strip(" ,.;:")
    return f"{kept[:1].upper()}{kept[1:]}"[:300] if len(kept) >= 3 else None


def _plain(raw: str) -> str:
    """Sin tildes ni mayúsculas, letra a letra: las posiciones valen en los dos textos."""
    return "".join(n if len(n := normalize(c)) == 1 else " " for c in raw)


def read_routine(
    question: str,
    *,
    find_kpi: Callable[[str], str | None],
    template: Callable[[str], str],
    has_project: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(cuándo, qué), o None si no pide nada que se repita.

    `has_project`: se habla de un proyecto, porque se nombra o porque está abierto.
    """
    raw = " ".join(question.split())
    text = _plain(raw)
    notify, report, task = (p.search(text) for p in (_NOTIFY, _REPORT, _TASK))
    if not (notify or report or task):
        return None
    if by_calendar := _calendar(text):
        trigger, rest = by_calendar
    else:
        start = _WHEN.search(text)
        condition = (
            _condition(text[start.start() :], find_kpi, has_project=has_project) if start else None
        )
        if condition is None and notify and _has(r"antes de", text):
            condition = _condition(text, find_kpi, has_project=has_project)
        if condition is None:
            return None
        trigger, rest = condition, text
    to, rest = _audience(rest)
    if task:
        title = _message(raw, _without(rest, task)) if by_calendar else _quoted(raw)
        return (trigger, {"kind": "task", "title": title[:240]}) if title else None
    if report and not (notify and notify.start() < report.start()):
        return trigger, {"kind": "report", "template": template(text), "to": _shared(to)}
    if notify is None:
        return None
    if not by_calendar:
        # La condición ya dice de qué se avisa.
        message = _quoted(raw)
        return trigger, {"kind": "notify", "to": to, **({"message": message} if message else {})}
    message = _message(raw, _without(rest, notify))
    return (trigger, {"kind": "notify", "to": to, "message": message}) if message else None


def is_unsupported(question: str) -> bool:
    """Pide algo que se repite, pero con un ritmo que las rutinas no tienen."""
    text = _plain(" ".join(question.split()))
    asks = any(p.search(text) for p in (_NOTIFY, _REPORT, _TASK))
    return asks and _UNSUPPORTED.search(text) is not None


def _shared(to: str) -> str:
    return "team" if to == "owner" else to


def _quoted(raw: str) -> str | None:
    found = re.search(r"[«\"“]([^»\"”]+)[»\"”]", raw)
    return found[1].strip()[:300] if found else None
