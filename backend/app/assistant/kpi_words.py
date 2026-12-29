"""De una frase a la fórmula de un KPI, sin modelo de lenguaje.

Se lee la frase entera: cada palabra tiene que encajar en algo que se sabe medir. Si alguna
sobra se dice cuál, en vez de proponer una fórmula que mide otra cosa con el nombre que ha
escrito la persona.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.assistant.spanish import number
from app.intelligence.kpi.metrics import metric_catalog
from app.intelligence.rag.search import normalize


class NotUnderstoodError(ValueError):
    """Lo que no se ha sabido leer. El mensaje se muestra tal cual."""


# ── Lo que se sabe medir ────────────────────────────────────────────────────
# De qué se habla y cómo está → una métrica o una cuenta corta con ellas.
_MEASURES: dict[str, dict[str, str]] = {
    "tarea": {
        "": "tasks_total",
        "open": "tasks_open",
        "done": "tasks_done",
        "doing": "tasks_in_progress",
        "blocked": "tasks_blocked",
        "overdue": "tasks_overdue",
        "critical overdue": "tasks_overdue_critical",
        "unassigned": "tasks_unassigned",
        "assigned": "tasks_open - tasks_unassigned",
        "soon": "tasks_due_7d",
        "on_time": "done_on_time",
        "done on_time": "done_on_time",
        "done overdue": "done_late",
        "done recent": "done_last_28d",
        "done weekly": "done_last_28d / 4",
    },
    "hito": {
        "": "milestones_total",
        "open": "milestones_total - milestones_done",
        "done": "milestones_done",
        "overdue": "milestones_overdue",
        "on_time": "milestones_on_time",
        "done on_time": "milestones_on_time",
    },
    "riesgo": {
        "": "risks_open",
        "open": "risks_open",
        "high": "risks_high",
        "critical": "risks_high",
        "unmitigated": "risks_unmitigated",
        "mitigated": "risks_open - risks_unmitigated",
    },
    "incidencia": {
        "": "issues_total",
        "open": "issues_open",
        "done": "issues_total - issues_open",
        "high": "issues_high",
        "critical": "issues_high",
        "reopened": "issues_reopened",
    },
    "cambio": {"": "changes_open", "open": "changes_open"},
    "decision": {
        "": "decisions_pending",
        "open": "decisions_pending",
        "overdue": "decisions_overdue",
    },
    "hora": {
        "": "actual_hours",
        "real": "actual_hours",
        "done": "earned_work",
        "estimated": "estimated_hours",
        "open": "planned_work - earned_work",
    },
    "trabajo": {
        "": "planned_work",
        "real": "actual_hours",
        "done": "earned_work",
        "estimated": "scheduled_work",
        "open": "planned_work - earned_work",
    },
    "persona": {"": "team_size", "assigned": "team_size", "over": "overallocated_people"},
    "coste": {"": "ac", "real": "ac", "spent": "ac"},
    "presupuesto": {"": "bac", "spent": "ac", "open": "bac - ac"},
}
# De qué es parte cada cosa, si solo se pide «porcentaje de…».
_WHOLES = {
    "tasks_done": "tasks_total",
    "tasks_open": "tasks_total",
    "tasks_in_progress": "tasks_total",
    "tasks_blocked": "tasks_open",
    "tasks_overdue": "tasks_open",
    "tasks_overdue_critical": "tasks_open",
    "tasks_unassigned": "tasks_open",
    "tasks_open - tasks_unassigned": "tasks_open",
    "tasks_due_7d": "tasks_open",
    # Como en «Entregas a tiempo»: solo cuentan las que tenían fecha con la que comparar.
    "done_on_time": "done_on_time + done_late",
    "done_late": "done_on_time + done_late",
    "milestones_done": "milestones_total",
    "milestones_total - milestones_done": "milestones_total",
    "milestones_overdue": "milestones_total",
    "milestones_on_time": "milestones_done + milestones_overdue",
    "risks_high": "risks_open",
    "risks_unmitigated": "risks_open",
    "risks_open - risks_unmitigated": "risks_open",
    "issues_open": "issues_total",
    "issues_total - issues_open": "issues_total",
    "issues_reopened": "issues_total",
    "issues_high": "issues_open",
    "decisions_overdue": "decisions_pending",
    "overallocated_people": "team_size",
    "ac": "bac",
    "ev": "bac",
    "bac - ac": "bac",
    "changes_approved_cost": "bac",
    "actual_hours": "estimated_hours",
    "earned_work": "planned_work",
    "planned_work - earned_work": "planned_work",
    "scope_added_hours": "baseline_hours",
}
# Cuanto menos, mejor.
_BAD = re.compile(
    r"^(?:tasks_(?:open|blocked|overdue|unassigned|due)|done_late|cycle|oldest|risk|issue_|"
    r"issues_(?!total -)|milestones_(?:overdue|total -)|milestone_delay|delay|forecast|changes|"
    r"decisions|overallocated|actual_hours|scope|ac\b|planned_work -)"
)
_GOOD = {"tasks_open - tasks_unassigned", "risks_open - risks_unmitigated"}

# ── Las palabras ────────────────────────────────────────────────────────────
# Clase, valor y cómo se escribe. En cada punto de la frase gana la primera que encaja.
_LEXICON: tuple[tuple[str, str, str], ...] = (
    ("metric", "milestone_delay_probability", r"probabilidad de retraso del (?:proximo )?hito"),
    ("metric", "delay_probability", r"(?:probabilidad|riesgo) de retraso"),
    ("metric", "risk_exposure", r"exposicion(?: al riesgo| a (?:los )?riesgos)?"),
    (
        "metric",
        "changes_approved_cost",
        r"cost[eo]s? (?:total )?de (?:los )?cambios(?: de alcance)?(?: aprobados)?",
    ),
    (
        "metric",
        "cycle_time_days",
        r"(?:duracion(?: media)?|tiempo (?:medio )?de ciclo)"
        r"(?: de (?:las |una |cada )?tareas?(?: (?:cerrad|terminad)as?)?)?",
    ),
    (
        "metric",
        "issue_resolution_days",
        r"(?:(?:tiempo|plazo|dias) (?:medi[oa]s? )?(?:de |en |para |hasta )?)?"
        r"(?:resolucion|resolver)(?: (?:de )?(?:las |una |cada )?incidencias?)?",
    ),
    ("metric", "oldest_block_days", r"bloqueo mas antiguo"),
    ("metric", "oldest_decision_days", r"decision(?: pendiente)? mas antigua"),
    (
        "metric",
        "forecast_slip_p80",
        r"(?:desvio|desfase|retraso) previsto(?: (?:del|en el) fin)?|"
        r"dias de retraso(?: previstos)?",
    ),
    (
        "metric",
        "avg_allocation_pct",
        r"(?:asignacion|dedicacion)(?: media)?(?: del equipo| de las personas)?",
    ),
    ("metric", "scope_added_hours", r"horas anadidas(?: desde la linea base)?"),
    ("metric", "baseline_hours", r"horas de la linea base"),
    (
        "metric",
        "done_last_28d / 4",
        r"(?:velocidad|ritmo)(?: de (?:cierre|entrega|trabajo))?(?: del equipo)?",
    ),
    ("metric", "issues_reopened", r"reaperturas?(?: de (?:las )?incidencias)?"),
    ("metric", "ac - ev", r"sobrecostes?"),
    ("metric", "ev", r"valor ganado|ev"),
    ("metric", "pv", r"valor planificado|pv"),
    ("metric", "ac", r"ac"),
    ("metric", "bac", r"bac"),
    # Cómo está
    ("state", "unassigned", r"sin (?:responsable|asignar|dueno|nadie)(?: asignad[oa])?"),
    ("state", "unmitigated", r"sin (?:plan(?: de mitigacion)?|mitigar|mitigacion)"),
    ("state", "mitigated", r"mitigad[oa]s?|con (?:plan(?: de mitigacion)?|mitigacion)"),
    ("state", "soon", r"que vencen(?: esta semana| pronto| en (?:7|siete) dias)?"),
    (
        "state",
        "open",
        r"abiert[oa]s?|pendientes?|restantes?|disponibles?|que (?:quedan?|faltan?)(?: por \w+)?|"
        r"(?:por|sin) (?:hacer|terminar|cerrar|acabar|resolver|tomar|gastar)",
    ),
    ("state", "weekly", r"(?:por|a la|cada) semana|semanal(?:es)?"),
    (
        "state",
        "recent",
        r"(?:por|al|cada|este|(?:en )?el ultimo) mes|mensual(?:es)?|"
        r"(?:en )?(?:las )?ultimas (?:4|cuatro) semanas|en 28 dias",
    ),
    (
        "state",
        "overdue",
        r"(?:vencid|atrasad|retrasad|incumplid)[oa]s?|con retraso|tarde|fuera de plazo",
    ),
    ("state", "on_time", r"a tiempo|en (?:plazo|fecha)|puntual(?:es)?"),
    ("state", "doing", r"en (?:curso|marcha)|empezad[oa]s?"),
    (
        "state",
        "done",
        r"(?:terminad|cerrad|completad|acabad|finalizad|resuelt|cumplid|alcanzad|entregad|hech)[oa]s?",
    ),
    ("state", "blocked", r"bloquead[oa]s?|parad[oa]s?"),
    ("state", "critical", r"critic[oa]s?"),
    ("state", "high", r"alt[oa]s?|graves?"),
    ("state", "reopened", r"reabiert[oa]s?"),
    ("state", "estimated", r"(?:estimad|previst|planificad)[oa]s?"),
    ("state", "real", r"real(?:es)?|(?:trabajad|dedicad|imputad|invertid)[oa]s?"),
    ("state", "spent", r"(?:gastad|consumid|usad|ejecutad)[oa]s?"),
    ("state", "over", r"sobre ?(?:asignad|cargad)[oa]s?|saturad[oa]s?"),
    ("state", "assigned", r"asignad[oa]s?"),
    ("state", "total", r"(?:en )?total(?:es)?|registrad[oa]s?"),
    # Cómo se relacionan
    ("share", "", r"porcentajes?|proporcion|tasa|cuota|(?:tanto )?por ciento|%"),
    ("between", "", r"diferencia entre"),
    ("minus", "", r"menos"),
    (
        "ratio",
        "",
        r"medi[oa]s? (?:de|por|en)(?: cada)?|(?:por|de|en) cada|dividid[oa]s? (?:por|entre)|"
        r"respecto (?:al?|del?)|frente al?|sobre|entre|por|/",
    ),
    ("and", "", r"y|e"),
    ("scale", "10", r"10|diez"),
    ("scale", "100", r"100|cien"),
    ("scale", "1000", r"1000|mil"),
    # De qué se habla
    ("noun", "tarea", r"tareas?|actividad(?:es)?|entregas?"),
    ("noun", "hito", r"hitos?"),
    ("noun", "riesgo", r"riesgos?"),
    ("noun", "incidencia", r"incidencias?|error(?:es)?|fallos?|defectos?|bugs?"),
    ("noun", "cambio", r"cambios?(?: de alcance)?"),
    ("noun", "decision", r"decision(?:es)?"),
    ("noun", "hora", r"horas?"),
    ("noun", "trabajo", r"trabajo|esfuerzo"),
    ("noun", "persona", r"personas?|equipo|integrantes?|miembros?"),
    ("noun", "coste", r"cost[eo]s?|gastos?|dinero|euros?"),
    ("noun", "presupuesto", r"presupuestos?"),
    # Lo que no cambia lo que se mide
    (
        "glue",
        "",
        r"el|la|los|las|lo|un|una|del?|al?|en|con|que|se|ha|han|hay|es|son|estan?|ya|hoy|ahora|mas|"
        r"su|sus|mis?|nuestr[oa]s?|numero|cantidad|cuant[oa]s?|tod[oa]s?|cada|medi[oa]s?|promedio|"
        r"ratio|relacion|indice|nivel|proyectos?|cartera|plan|actual(?:es|mente)?|"
        r"quiero|necesito|crear?|creame|dame|me|gustaria|saber|ver|kpis?|indicador(?:es)?|"
        r"mid[ea]n?|medir|muestr[ea]|calcul[ea]r?",
    ),
)
_TOKENS = re.compile(
    "|".join(f"(?P<w{i}>(?:{pattern})(?!\\S))" for i, (_, _, pattern) in enumerate(_LEXICON))
    + r"|(?P<other>\S+)"
)
_TARGET = re.compile(
    r"[,;]?\s*\b(?:y |con |para )?(?:un |el |su )?(?:objetivo|meta)\b\s*(?:de|del|es|en|:|=)?\s*"
    r"(?:el |un )?(?P<value>\d[\d.,]*\d|\d)\s*(?:%|€|por ciento\b|d[ií]as\b|horas\b|euros\b)?",
    re.IGNORECASE,
)


@dataclass(slots=True)
class _Part:
    """Una de las cantidades de la frase, y cómo se une a la anterior."""

    relation: str | None
    noun: str | None
    metric: str | None = None
    states: set[str] = field(default_factory=set)
    words: list[int] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Amount:
    formula: str
    label: str
    unit: str

    @property
    def inner(self) -> str:
        return f"({self.formula})" if re.search(r" [+-] ", self.formula) else self.formula

    @property
    def less_is_better(self) -> bool:
        return self.formula not in _GOOD and bool(_BAD.match(self.formula.lstrip("(")))


@dataclass(frozen=True, slots=True)
class Reading:
    formula: str
    description: str
    unit: str
    less_is_better: bool
    target: float | None
    # La frase sin el objetivo, que es el nombre del KPI.
    text: str


def _lower(label: str) -> str:
    return label[:1].lower() + label[1:]


def amount(formula: str) -> Amount:
    """Una métrica o una cuenta corta con ellas, con su nombre en palabras."""
    catalog = metric_catalog()
    pieces = formula.split(" ")
    signs = {"+": "más", "-": "menos", "/": "entre"}
    words = [signs.get(p) or (_lower(catalog[p].label) if p in catalog else p) for p in pieces]
    label = " ".join(words)
    unit = catalog[pieces[0]].unit if "/" not in pieces else "number"
    return Amount(formula, label[:1].upper() + label[1:], unit)


class _Phrase:
    """La frase por palabras: se compara sin acentos y se cita tal como se escribió."""

    def __init__(self, text: str) -> None:
        clean = unicodedata.normalize("NFC", text)
        self.words = re.findall(r"\w+|[%/]", clean)
        plain = [normalize(word) for word in self.words]
        self.plain = " ".join(plain)
        self._starts: dict[int, int] = {}
        at = 0
        for index, word in enumerate(plain):
            self._starts[at] = index
            at += len(word) + 1

    def tokens(self) -> Iterator[tuple[str, str, list[int]]]:
        for match in _TOKENS.finditer(self.plain):
            first = self._starts[match.start()]
            own = list(range(first, first + match[0].count(" ") + 1))
            if match.lastgroup == "other" or match.lastgroup is None:
                yield "other", match[0], own
            else:
                kind, value, _ = _LEXICON[int(match.lastgroup[1:])]
                yield kind, value, own

    def quote(self, indexes: list[int]) -> str:
        return "«" + " ".join(self.words[min(indexes) : max(indexes) + 1]) + "»"


def _parts(phrase: _Phrase) -> tuple[list[_Part], bool, int]:
    parts: list[_Part] = []
    unknown: list[int] = []
    waiting: list[tuple[str, list[int]]] = []  # Estados que aún no se sabe de qué son.
    relation: str | None = None
    is_share = is_between = False
    scale = 1

    def attach(part: _Part) -> None:
        for state, own in waiting:
            part.states.add(state)
            part.words += own
        waiting.clear()
        parts.append(part)

    for kind, value, own in phrase.tokens():
        if kind == "other":
            unknown += own
        elif kind == "share":
            is_share = True
        elif kind == "between":
            is_between = True
        elif kind in ("ratio", "minus", "and"):
            # «Bloqueadas sobre las abiertas»: se sigue hablando de tareas.
            if relation and waiting and parts:
                attach(_Part(relation, parts[-1].noun))
            relation = "minus" if kind == "and" and is_between else kind
        elif kind == "scale" and relation == "ratio" and not waiting:
            scale = int(value)
        elif kind == "scale":
            unknown += own
        elif kind == "state":
            if parts and not relation:
                parts[-1].states.add(value)
                parts[-1].words += own
            else:
                waiting.append((value, own))
        elif kind in ("noun", "metric"):
            is_noun = kind == "noun"
            attach(_Part(relation, value if is_noun else None, None if is_noun else value))
            parts[-1].words += own
            if len(parts) > 1 and relation is None:
                raise NotUnderstoodError(
                    f"No sé qué relación hay entre {phrase.quote(parts[-2].words)} y "
                    f"{phrase.quote(parts[-1].words)}."
                )
            relation = None
    if waiting and relation and parts and parts[-1].noun:
        attach(_Part(relation, parts[-1].noun))
    unknown += [index for _, own in waiting for index in own]
    if unknown and parts:
        raise NotUnderstoodError(
            f"No sé medir {phrase.quote(sorted(unknown))} con los datos que hay."
        )
    if not parts:
        raise NotUnderstoodError("No he reconocido ninguna métrica.")
    return parts, is_share, scale


def _measure(part: _Part, phrase: _Phrase) -> Amount:
    states = part.states - {"total"}
    if part.metric and not states:
        return amount(part.metric)
    if part.noun:
        known = _MEASURES[part.noun]
        # Lo que está bloqueado, vencido o sin asignar está abierto: decirlo no cambia nada.
        for wanted in (states, states - {"open"}):
            if formula := known.get(" ".join(sorted(wanted))):
                return amount(formula)
    raise NotUnderstoodError(f"No hay ningún dato de {phrase.quote(part.words)}.")


def _joined(first: Amount, second: Amount, relation: str) -> Amount:
    if first.unit != second.unit:
        raise NotUnderstoodError(
            f"No se pueden juntar «{_lower(first.label)}» y «{_lower(second.label)}»: "
            "no se miden en lo mismo."
        )
    sign, word = ("-", "menos") if relation == "minus" else ("+", "más")
    return Amount(
        f"{first.formula} {sign} {second.inner if sign == '-' else second.formula}",
        f"{first.label} {word} {_lower(second.label)}",
        first.unit,
    )


def read_kpi(text: str) -> Reading:
    """La fórmula que dice la frase. Lanza `NotUnderstoodError` si algo no se sabe leer."""
    found = _TARGET.search(text)
    target = number(found["value"]) if found else None
    rest = (text[: found.start()] + text[found.end() :]).strip() if found else text.strip()
    phrase = _Phrase(rest)
    parts, is_share, scale = _parts(phrase)

    top, bottom = _measure(parts[0], phrase), None
    for part in parts[1:]:
        value = _measure(part, phrase)
        if bottom is not None:
            raise NotUnderstoodError("Solo sé dividir una vez. Escribe la fórmula a mano.")
        if part.relation == "ratio":
            bottom = value
        else:
            top = _joined(top, value, part.relation or "and")
    if is_share and bottom is None and top.unit not in ("pct", "chance"):
        whole = _WHOLES.get(top.formula)
        if whole is None:
            raise NotUnderstoodError(
                f"¿Qué porcentaje? Di sobre qué: «{_lower(top.label)} sobre…»."
            )
        bottom = amount(whole)

    if bottom is None or bottom.formula == top.formula:
        return Reading(top.formula, f"{top.label}.", top.unit, top.less_is_better, target, rest)
    formula = f"{top.inner} / {bottom.inner}"
    description = f"{top.label} entre {_lower(bottom.label)}."
    if is_share:
        formula, unit = f"100 * {formula}", "pct"
    elif scale > 1:
        formula = f"{scale} * {formula}"
        description = f"{top.label} por cada {scale} de {_lower(bottom.label)}."
        unit = "number" if top.unit in (bottom.unit, "count") else top.unit
    else:
        unit = "ratio" if top.unit == bottom.unit else "number" if top.unit == "count" else top.unit
    return Reading(formula, description, unit, top.less_is_better, target, rest)
