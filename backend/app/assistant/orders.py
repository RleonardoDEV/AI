"""Órdenes: lo que se pide crear, cambiar o preparar, tal como se dice.

Aquí no se ejecuta ninguna. Todas acaban en una propuesta que confirma la persona.
"""

from __future__ import annotations

import datetime as dt
import itertools
import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from app.assistant import spanish
from app.assistant.about import draw_chart
from app.assistant.reading import (
    QUOTED,
    Plan,
    Reading,
    Step,
    ask_project,
    fold,
    has,
    kpi_in,
    mentioned_people,
    mentioned_project,
    mentioned_task,
    misspelt_tasks,
    plain,
    quoted,
    similar_tasks,
)
from app.assistant.routine_words import is_unsupported, read_routine
from app.intelligence.rag.search import normalize
from app.schemas.domain import TaskRow, TaskStatus

Change = dict[str, Any]

_POLITE = (
    r"(?:por favor,?\s*)?(?:(?:me\s+)?puedes\s+|podr[ií]as\s+|quiero\s+(?:que\s+)?|necesito\s+)?"
)

# ── Crear ───────────────────────────────────────────────────────────────────
_CREATE = re.compile(
    rf"^\W*{_POLITE}"
    r"(?P<verb>cr[eé]a(?:r|me)?|a[ñn][aá]d(?:e|ir|eme)|agr[eé]ga(?:r|me)?|ap[uú]nta(?:r|me)?|"
    r"reg[ií]stra(?:r|me)?|abr(?:e|ir)|pon(?:er|me)?|an[oó]ta(?:r|me)?|da(?:r|me)? de alta)\s+"
    r"(?P<which>(?:(?:una?|unos|unas|el|la|los|las|est[oae]s?|otr[oa]s?|nuev[oa]s?|"
    r"siguientes?|vari[oa]s|\d{1,2}|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)\s+)*)"
    r"(?P<what>tareas?|hitos?|riesgos?|incidencias?|decisi[oó]n(?:es)?|cambios?)\b\s*"
    r"(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_WHEN = r"(?=\d|día|dia|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|pr[oó]ximo|mes)"
_HOURS = r"\d+(?:[.,]\d+)?\s*(?:h|horas?)"
# Dónde deja de ser el título y empieza quién, cuándo o cómo.
_TITLE_END = re.compile(
    r"\s*(?:[,;.]\s|[,;.]$|\s(?:asignad[oa]s?|a cargo de|responsable|con fecha|con prioridad|"
    r"de prioridad|prioridad|para mañana|en el proyecto|con probabilidad|con impacto)\b|"
    rf"\s(?:antes del|para el|hasta el|el|este) {_WHEN}|\s(?:de|en|con)\s+{_HOURS}\b)",
    re.IGNORECASE,
)
_ATTRIBUTE = re.compile(
    r"^\s*(?:asignad[oa]s?|a cargo de|responsable|(?:con|de)\s+(?:fecha|prioridad|probabilidad|"
    r"impacto|gravedad)|prioridad|probabilidad|impacto|gravedad|urgentes?|antes del?|"
    rf"(?:para|hasta|el|este)\s+(?:(?:el|la|este|mañana)\s+)?{_WHEN}|para mañana|{_HOURS})\b",
    re.IGNORECASE,
)
# Entre «crea una tarea» y los dos puntos: si solo hay esto, el título viene después.
_HEADER = (
    frozenset(
        normalize(
            "a al con de del e el en la las lo los para por que un una y ya esta estas este estos "
            "siguiente siguientes nuevo nueva nuevos nuevas proyecto pendiente pendientes abierto "
            "abierta tomar prioridad probabilidad impacto gravedad alta alto altas altos baja bajo "
            "media medio urgente urgentes importante importantes critico critica antes hasta fecha "
            "asignada asignado asignadas asignados cargo responsable dia h hora horas"
        ).split()
    )
    | spanish.CALENDAR_WORDS
)
_BULLET = re.compile(r"^\s*(?:[-*•·–]|\d{1,2}[.)])\s+")

_LEVELS = {"HIGH": r"alt[oa]s?|critic[oa]s?|maxim[oa]", "LOW": r"baj[oa]s?|minim[oa]"}
_LEVELS["MEDIUM"] = r"medi[oa]s?|normal"
_ANY_LEVEL = "|".join(_LEVELS.values())


def _level(text: str, about: str = "prioridad|probabilidad|impacto|gravedad") -> str | None:
    """«Prioridad alta», «alta prioridad» o «urgente». «Dar de alta» no es una prioridad."""
    after = re.search(rf"\b(?:{about})\s+(?:(?:a|es|muy)\s+)*({_ANY_LEVEL})\b", text)
    before = re.search(rf"\b({_ANY_LEVEL})\s+(?:{about})\b", text)
    if found := after or before:
        return next(level for level, pattern in _LEVELS.items() if has(pattern, found[1]))
    return "HIGH" if has(r"urgentes?|muy importantes?", text) else None


def _hide(text: str) -> str:
    """Con lo que va entre comillas tapado, sin mover nada de sitio."""
    return re.sub(QUOTED, lambda m: "_" * len(m[0]), text)


def _owner(text: str, r: Reading) -> tuple[str, str] | None:
    """(persona, cómo se dice): solo si se le encarga, no si sale en el título."""
    plain_text = fold(text)
    for person in mentioned_people(normalize(text), r.scoped):
        for name in (person, person.split()[0]):
            pattern = (
                r"\s*(?:,\s*|\()?(?:asignad[oa]s?\s+a|a cargo de|responsable:?|que l[ao]s?\s+"
                rf"(?:lleve|haga)|para|,|\()\s*{re.escape(normalize(name))}\b\)?"
            )
            if match := re.search(pattern, plain_text):
                return person, text[match.start() : match.end()]
    return None


def _names(r: Reading, *, whole: bool) -> str:
    """Patrón de cómo se puede nombrar el proyecto, para buscarlo con `fold`."""
    if r.item is None:
        return r"(?!)"
    name = normalize(r.item.name)
    options = {name, normalize(r.item.project.code)}
    if not whole:
        options |= {w for w in re.findall(r"\w+", name) if len(w) > 3}
    longest = sorted(options, key=len, reverse=True)
    return "|".join(re.escape(option) for option in longest)


def _title(text: str, r: Reading) -> str:
    """Lo que nombra el elemento, sin quién lo lleva, para cuándo ni en qué proyecto."""
    if (name := quoted(text)) is not None:
        return name
    text = re.sub(
        r"^\s*(?::|para que|para|de que|de|que|llamad[oa]|sobre)\s+", "", text.strip(" :")
    )
    if owner := _owner(text, r):
        text = text.replace(owner[1], ", ", 1)
    text = _TITLE_END.split(text, maxsplit=1)[0].strip(" ,.;:")
    place = rf"\s+en\s+(?:el\s+)?(?:proyecto\s+)?(?:{_names(r, whole=True)})\s*$"
    if match := re.search(place, fold(text)):
        text = text[: match.start()]
    return f"{text[:1].upper()}{text[1:]}"[:240]


def _split_header(rest: str, r: Reading) -> tuple[str, str]:
    """«Pendiente en ERP: elegir proveedor» → («Pendiente en ERP», «elegir proveedor»)."""
    lead = re.match(
        rf"\s*(?:en|a|al|de|del|para)\s+(?:el\s+|la\s+)?(?:proyecto\s+)?"
        rf"(?:{_names(r, whole=True)})\b(?!\s+(?:de|del|a|al)\b)",
        fold(rest),
    )
    if lead:
        rest = rest[lead.end() :]
    # «A las 9:30» no separa nada.
    colon = re.search(r":(?!\d)|\n", _hide(rest))
    if colon is None:
        return "", rest
    head, tail = rest[: colon.start()], rest[colon.end() :]
    text = normalize(head)
    for person in mentioned_people(text, r.scoped):
        text = re.sub(rf"\b{re.escape(normalize(person))}\b", " ", text)
        text = re.sub(rf"\b{re.escape(normalize(person).split()[0])}\b", " ", text)
    text = re.sub(rf"\b(?:{_names(r, whole=False)})\b", " ", text)
    words = re.findall(r"\w+", text)
    is_header = all(w in _HEADER or w.isdigit() for w in words)
    return (head, tail) if is_header and tail.strip() else ("", rest)


def _split_list(text: str) -> tuple[list[str], str]:
    """Los elementos de una enumeración y lo que, detrás, vale para todos."""
    lines = [_BULLET.sub("", line).strip(" .;") for line in text.splitlines()]
    lines = [line for line in lines if line]
    if len(lines) > 1:
        return lines, ""
    text = " ".join(lines)
    hidden = _hide(text)
    marks = [m.span() for m in re.finditer(r"\s*;\s*" if ";" in hidden else r"\s*,\s+", hidden)]
    cuts = [(0, 0), *marks, (len(text), 0)]
    entries: list[str] = []
    for chunk in (text[a[1] : b[0]] for a, b in itertools.pairwise(cuts)):
        if entries and _ATTRIBUTE.match(chunk):
            entries[-1] += f", {chunk}"
        elif chunk.strip():
            entries.append(chunk)
    if not entries:
        return [], ""
    last, common = entries[-1], ""
    detail = re.search(r",\s", _hide(last))
    if detail and not re.match(r"\s*asignad[oa]\b", last[detail.end() :], re.IGNORECASE):
        last, common = last[: detail.start()], last[detail.end() :]
    if len(entries) > 1 and re.match(r"[ye]\s", last, re.IGNORECASE):
        last = last[2:]
    elif joints := list(re.finditer(r"\s+[ye]\s+", _hide(last), re.IGNORECASE)):
        # «A, b y c»: la última «y» separa. Las de antes son parte de un título.
        entries[-1:] = [last[: joints[-1].start()], last[joints[-1].end() :]]
        last = entries[-1]
    entries[-1] = last
    return entries, common


_REGISTER = {"incidencia": "ISSUE", "decision": "DECISION", "cambio": "CHANGE"}


def _new_item(what: str, text: str, common: str, r: Reading) -> Change | None:
    """Un alta. Lo que se dice de ella va delante de lo que vale para todas."""
    title = _title(text, r)
    if not title:
        return None
    own, shared = normalize(text), normalize(common)
    days = spanish.dates(own, r.today) or spanish.dates(shared, r.today)
    lead = _owner(text, r) or _owner(common, r)
    owner = {"owner": lead[0]} if lead else {}
    level = _level(own) or _level(shared)
    body: Change
    if what in ("tarea", "hito"):
        body = {"title": title, **owner}
        if days:
            body["planned_end"] = str(days[-1])
            if len(days) > 1:
                body["planned_start"] = str(days[0])
        if level:
            body["priority"] = level
        if what == "hito":
            body["milestone"] = True
        elif hours := re.search(rf"\b({_HOURS})\b", own):
            body["estimated_hours"] = spanish.number(re.split(r"\s|h", hours[1])[0])
        return {"kind": "create_task", "body": body}
    due = {"due_date": str(days[-1])} if days else {}
    if what == "riesgo":
        both = f"{own} {shared}"
        probability, impact = _level(both, "probabilidad"), _level(both, "impacto")
        # «Impacto alto» no dice nada de la probabilidad.
        other = "MEDIUM" if probability or impact else level or "MEDIUM"
        body = {"description": title, **owner, **due}
        body |= {"probability": probability or other, "impact": impact or other}
        return {"kind": "create_risk", "body": body}
    body = {"kind": _REGISTER[what], "title": title, **owner, **due}
    if what == "incidencia":
        body["severity"] = level or "MEDIUM"
    return {"kind": "create_register", "body": body}


def _creations(r: Reading) -> tuple[str, list[Change], bool] | None:
    """(qué se crea, altas, si es una enumeración)."""
    match = _CREATE.match(r.raw)
    if match is None:
        return None
    noun = normalize(match["what"])
    is_list = noun.endswith("s")
    what = re.sub(r"(?<=on)es$|s$", "", noun)
    if normalize(match["verb"]).startswith("pon") and r.task and not has("una?", match["which"]):
        # «Pon la tarea B4 al 50 %» no es un alta.
        return None
    head, rest = _split_header(match["rest"], r)
    entries, common = _split_list(rest) if is_list else ([rest], "")
    common = f"{head} {common}".strip()
    items = [item for e in entries if (item := _new_item(what, e, common, r)) is not None]
    return (what, items, is_list) if items else None


# ── Cambiar ─────────────────────────────────────────────────────────────────
_STATES = (
    (TaskStatus.DONE, r"terminad[oa]|hech[oa]|completad[oa]|cerrad[oa]|finalizad[oa]"),
    (TaskStatus.BLOCKED, r"bloquead[oa]"),
    (TaskStatus.IN_PROGRESS, r"en curso|empezad[oa]|iniciad[oa]|en marcha"),
    (TaskStatus.CANCELLED, r"cancelad[oa]|descartad[oa]"),
    (TaskStatus.NOT_STARTED, r"pendiente|sin empezar"),
)
# «Cierra B4»: el propio verbo dice cómo queda.
_ACTIONS = (
    (TaskStatus.DONE, r"cierra|termina|completa|finaliza"),
    (TaskStatus.BLOCKED, r"bloquea"),
    (TaskStatus.IN_PROGRESS, r"desbloquea|empieza|inicia|reabre"),
    (TaskStatus.CANCELLED, r"cancela|descarta|anula"),
)
_REASON = re.compile(r"\b(?:porque|ya que|a la espera de(?: que)?|:)\s*(\S.+)$", re.IGNORECASE)


def _starts(pattern: str, r: Reading) -> bool:
    """La orden empieza por ahí. «¿Termina a tiempo?» es una pregunta."""
    return "?" not in r.raw and re.match(rf"(?:por favor )?(?:{pattern})\b", r.text) is not None


def _update(r: Reading) -> Change | None:
    if r.task is None:
        return None
    body: Change = {}
    if r.has(r"marca\w*|pon\w*|pasa\w*|da|cambia\w*|actualiza\w*"):
        state = next((s for s, pattern in _STATES if r.has(pattern)), None)
        if state is not None:
            body["status"] = state.value
    for state, verb in _ACTIONS:
        if _starts(rf"(?:{verb})(?:l[ao])?", r):
            body["status"] = state.value
    if body.get("status") == TaskStatus.BLOCKED and (reason := _REASON.search(_hide(r.raw))):
        body["blocked_reason"] = r.raw[reason.start(1) :].strip(" .")[:240]
    if r.has(r"asigna\w*|reasigna\w*") and r.people:
        body["owner"] = r.people[-1]
    if r.has(r"pon\w*|actualiza\w*|marca\w*") and (pct := spanish.percent(r.text)) is not None:
        body["progress_pct"] = min(100.0, pct)
        body.pop("status", None)
    if r.has("prioridad") and (level := _level(r.text)):
        body["priority"] = level
    days = spanish.dates(r.text, r.today)
    if r.has(r"mueve\w*|cambia\w*|pasa\w*|replanifica\w*|retrasa\w*|aplaza\w*|adelanta\w*"):
        if days and not body:
            body["planned_end"] = str(days[-1])
        elif (moved := _moved(r)) and not body:
            body["planned_end"] = str(moved)
    return {"kind": "update_task", "task": r.task.task_id, "body": body} if body else None


def _moved(r: Reading) -> dt.date | None:
    """«Retrasa B4 una semana»: desde la fecha que tiene, sin caer en fin de semana."""
    days = spanish.duration(r.text)
    if r.task is None or r.task.planned_end is None or not days:
        return None
    is_earlier = r.has(r"adelanta\w*")
    day = r.task.planned_end + dt.timedelta(days=-days if is_earlier else days)
    while day.weekday() > 4:
        day += dt.timedelta(days=-1 if is_earlier else 1)
    return day


def _unknown_task(r: Reading) -> str | None:
    """El nombre de una tarea que se pide cambiar y no existe."""
    verbs = "|".join(verb for _, verb in _ACTIONS)
    changes = r"marca|pon|pasa|cambia|actualiza|asigna|reasigna|mueve|retrasa|aplaza|adelanta"
    if r.task is not None or not _starts(rf"(?:{verbs}|{changes})", r):
        return None
    if name := quoted(r.raw):
        return name
    match = re.search(
        r"\b(?:la tarea|el hito)\s+(\S.*?)(?=\s+(?:como|a|al|para|en|de|hasta|por)\s|[,.;]|$)",
        r.raw,
        re.IGNORECASE,
    )
    return match[1] if match else None


# ── Varias órdenes en una frase ─────────────────────────────────────────────
# «Marca B4 como terminada y crea la tarea…»: dónde empieza cada una. Solo cuentan los
# imperativos: en «crea la tarea Revisar y cambiar el contrato» hay una sola.
_VERBS = (
    r"cr[eé]a|a[ñn][aá]de|agr[eé]ga|ap[uú]nta|reg[ií]stra|abre|an[oó]ta|m[aá]rca|pon|p[aá]sa|"
    r"c[aá]mbia|actual[ií]za|as[ií]gna|reas[ií]gna|mu[eé]ve|replanif[ií]ca|haz|prepara|gen[eé]ra|"
    r"dib[uú]ja|m[aá]nda|env[ií]a|recu[eé]rda|av[ií]sa|gu[aá]rda|cierra|completa|cancela|"
    r"bloqu[eé]a|desbloqu[eé]a|retr[aá]sa|apl[aá]za|adel[aá]nta"
)
_ORDER = rf"(?:{_VERBS})(?:me|se)?(?:l[aeo]s?)?"
_NEXT_ORDER = re.compile(
    r"(?:\s*[,;.]\s*(?:y\s+)?|\s+y\s+)(?:luego\s+|despu[eé]s\s+|tambi[eé]n\s+|adem[aá]s,?\s+)*"
    rf"(?={_ORDER}\b)",
    re.IGNORECASE,
)
_PLACE = re.compile(
    rf"^\W*(?:en|para|dentro de)\s+(?P<where>[^,:;.\n]{{1,60}}?)\s*[,:]?\s+(?={_POLITE}{_ORDER}\b)",
    re.IGNORECASE,
)


def _piece(r: Reading, raw: str) -> Reading:
    """Una parte de la frase, con la persona y la tarea que nombra."""
    text = plain(raw)
    people = mentioned_people(text, r.scoped)
    return replace(r, raw=raw, text=text, people=people, task=mentioned_task(raw, r.item))


def without_place(r: Reading) -> Reading:
    """«En ERP, crea…» empieza por la orden."""
    place = _PLACE.match(r.raw)
    if place is None or r.item is None:
        return r
    if mentioned_project(normalize(place["where"]), [r.item.project]) is None:
        return r
    return _piece(r, r.raw[place.end() :])


def _orders(r: Reading) -> list[Reading]:
    cuts = [(0, 0), *(m.span() for m in _NEXT_ORDER.finditer(_hide(r.raw))), (len(r.raw), 0)]
    parts = [r.raw[a[1] : b[0]] for a, b in itertools.pairwise(cuts)]
    return [r] if len(parts) == 1 else [_piece(r, raw) for raw in parts]


def _complete(r: Reading, made: Sequence[Change]) -> bool:
    """«Crea la tarea X y asígnala a Marta»: completa lo que se acaba de crear."""
    if not made:
        return False
    # «Asígnalas» habla de todas; «asígnala», de la última.
    chosen = made if r.has(r"\w+(?:las|los|les)") else made[-1:]
    extra: Change = {}
    if r.has(r"(?:re)?asigna\w*") and r.people:
        extra["owner"] = r.people[-1]
    is_task = made[-1]["kind"] == "create_task"
    if is_task and r.has(r"pon\w*") and (level := _level(r.text)):
        extra["priority"] = level
    if r.has(r"pon\w*") and (days := spanish.dates(r.text, r.today)):
        extra["planned_end" if is_task else "due_date"] = str(days[-1])
    for change in chosen:
        change["body"] |= extra
    return bool(extra)


def propose(r: Reading) -> Plan | None:
    items: list[Change] = []
    others: list[Step] = []
    skipped: list[str] = []
    before: TaskRow | None = None
    # Lo último que se ha creado, y de qué tipo si era una enumeración.
    made: list[Change] = []
    listed: str | None = None
    for piece in _orders(without_place(r)):
        if created := _creations(piece):
            what, made, is_list = created
            items += made
            listed, before = what if is_list else None, None
            continue
        # «…y asígnala a Marta»: la de antes.
        order = replace(piece, task=before) if piece.task is None and before else piece
        if (change := _update(order)) is not None:
            before, made, listed = order.task, [], None
            last = items[-1] if items else {}
            if last.get("task") == change["task"]:
                last["body"] |= change["body"]
            else:
                items.append(change)
            continue
        before = None
        if _complete(piece, made):
            continue
        other = report(piece) or (draw_chart(piece) if items else None)
        if other and other.steps:
            others += other.steps
        elif listed and not _is_for_me(piece) and (item := _new_item(listed, piece.raw, "", piece)):
            # «Crea estas tareas: revisa el contrato, prepara la sala y envía el acta».
            items.append(item)
            made.append(item)
        else:
            skipped.append(piece.raw.strip(" ,.;"))
    if not items:
        name = _unknown_task(without_place(r))
        return _no_such_task(r, name) if name else None
    if r.item is None:
        return ask_project(r, is_order=True)
    propose_all = Step("propose_changes", {"project": r.project, "items": items})
    return Plan((propose_all, *others), skipped=tuple(skipped))


def _is_for_me(r: Reading) -> bool:
    """«Avísame», «mándame el informe»: se le pide al copiloto, no es otra tarea."""
    return re.match(rf"\W*(?:{_VERBS})(?:me|selo|sela|les?|nos)", r.raw, re.IGNORECASE) is not None


def _no_such_task(r: Reading, name: str) -> Plan:
    if r.item is None:
        return Plan(
            say=f"Ningún proyecto tiene una sola tarea que se llame «{name}». Dime de cuál hablas.",
            follow_ups=("¿Qué tareas hay abiertas?",),
        )
    alike = (similar_tasks(normalize(name), r.item) or misspelt_tasks(name, r.item))[:3]
    again = [r.raw.replace(name, task.task) for task in alike if name in r.raw]
    return Plan(
        say=f"No encuentro ninguna tarea que se llame «{name}» en {r.item.name}.",
        follow_ups=(*again, f"¿Qué tareas hay abiertas en {r.item.name}?")[:3],
    )


# ── Línea base ──────────────────────────────────────────────────────────────
def take_baseline(r: Reading) -> Plan | None:
    """«Guarda una línea base de ERP»."""
    order = without_place(r)
    if not order.has(r"lineas? base|baseline") or not _starts(
        r"(?:puedes |quiero |necesito )?(?:guarda|crea|haz|toma|saca|fija|establece|congela|"
        r"registra|anade|pon)\w*",
        order,
    ):
        return None
    if r.item is None:
        return ask_project(r, is_order=True)
    args: dict[str, Any] = {"project": r.project}
    if name := quoted(r.raw):
        args["name"] = name
    if order.has("referencia"):
        args["is_reference"] = True
    return Plan(
        (Step("propose_baseline", args),),
        ("¿Qué ha cambiado desde la línea base?", "¿Cuándo terminará el proyecto?"),
    )


# ── Informes ────────────────────────────────────────────────────────────────
# De la plantilla más concreta a la más general.
_TEMPLATES = (
    ("finance", r"economic\w*|financier\w*|presupuest\w*|costes?|gastos?"),
    ("risks", r"riesgos?|calidad|incidencias?"),
    ("team", r"equipos?|cargas?|recursos"),
    ("steering", r"comite|seguimiento|direccion|mensual"),
)
_PERIODS = ((90, r"trimestr\w*"), (30, r"mensual|mes"), (14, r"quincena\w*"), (7, r"semana\w*"))


def report(r: Reading) -> Plan | None:
    """«Prepara el informe semanal», «necesito una presentación para el comité»."""
    asks = r.has(
        r"crea\w*|genera\w*|prepara\w*|haz\w*|hacer?|redacta\w*|monta\w*|necesito|quiero|dame|"
        r"nuev[oa]"
    )
    if re.match(r"(?:informe|reporte)\b", r.text) is None and not (
        asks and r.has(r"informes?|reportes?|presentacion\w*|diapositivas|powerpoint")
    ):
        return None
    args: dict[str, Any] = {"template": _template(r), "projects": [r.project]}
    if days := next((n for n, pattern in _PERIODS if r.has(pattern)), None):
        args["days"] = days
    return Plan(
        (Step("propose_report", args),),
        ("¿Qué es lo más urgente?", "¿Qué ha cambiado esta semana?"),
    )


def _template(r: Reading) -> str:
    key = next((name for name, pattern in _TEMPLATES if r.has(pattern)), "weekly")
    return "portfolio" if r.item is None and key in ("weekly", "steering") else key


# ── Rutinas ─────────────────────────────────────────────────────────────────
def routine(r: Reading) -> Plan | None:
    """«Avísame cuando…», «cada lunes envíame el informe semanal»."""
    if is_unsupported(r.raw):
        return Plan(
            say="Las rutinas se repiten cada día laborable, cada semana o cada mes. "
            "Dímelo con uno de esos ritmos y te la preparo.",
            follow_ups=("Cada lunes envíame el informe semanal",),
        )

    def kpi_named(text: str) -> str | None:
        found = kpi_in(replace(r, text=text))
        return found.key if found else None

    found = read_routine(
        r.raw,
        find_kpi=kpi_named,
        template=lambda _: _template(r),
        has_project=r.item is not None,
    )
    if found is None:
        return None
    trigger, action = found
    is_shared = action["kind"] == "task" or action.get("to") in ("team", "lead")
    needs_one = trigger["kind"] == "calendar" or action["kind"] != "notify"
    if r.item is None and is_shared and needs_one:
        return ask_project(r, is_order=True)
    args = {"trigger": trigger, "action": action, "project": r.project}
    return Plan(
        (Step("propose_routine", args),),
        ("¿Qué tareas están bloqueadas?", "¿Qué alertas hay abiertas?"),
    )
