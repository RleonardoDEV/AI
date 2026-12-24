"""De una frase a un KPI: «porcentaje de tareas bloqueadas» → 100 * tasks_blocked / tasks_open.

La fórmula, la escriba el modelo o este módulo, pasa por el mismo evaluador cerrado
que las que escriben las personas.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, ValidationError

from app.intelligence.kpi.catalog import UNITS
from app.intelligence.kpi.formula import FUNCTION_NAMES, FormulaError, parse_formula
from app.intelligence.kpi.metrics import MetricDef, metric_catalog
from app.intelligence.rag.search import normalize
from app.llm.base import JsonSchema, LLMClient, Message, Reply, Stop, llm_error


class KpiDraft(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=600)
    formula: str = Field(min_length=1, max_length=400)
    unit: str
    direction: str
    target: float | None = None


# ── Sin proveedor ───────────────────────────────────────────────────────────
# Cómo se nombra cada métrica al hablar. De lo más concreto a lo más general.
_PHRASES = tuple(
    (re.compile(rf"\b(?:{pattern})\b"), key)
    for pattern, key in (
        (r"sin (?:responsable|asignar|dueno)", "tasks_unassigned"),
        (r"riesgos? (?:sin|no) .*|sin (?:mitigar|mitigacion|plan)", "risks_unmitigated"),
        (r"riesgos? (?:mas )?(?:altos?|graves?|criticos?)", "risks_high"),
        (r"exposicion", "risk_exposure"),
        (r"riesgos?", "risks_open"),
        (r"hitos? .*(?:a tiempo|en plazo)", "milestones_on_time"),
        (r"hitos? (?:vencidos?|retrasados?|incumplidos?)", "milestones_overdue"),
        (r"hitos? (?:cumplidos?|terminados?|alcanzados?)", "milestones_done"),
        (r"hitos?", "milestones_total"),
        (r"a tiempo|en plazo|puntual\w*", "done_on_time"),
        (r"(?:cerrad|terminad|acabad)\w* (?:con retraso|tarde)", "done_late"),
        (r"criticas? (?:vencidas?|retrasadas?)", "tasks_overdue_critical"),
        (r"tareas? (?:cerrad|terminad|completad|acabad|hech)\w*", "tasks_done"),
        (r"tareas? bloquead\w*|bloque\w*", "tasks_blocked"),
        (r"tareas? .*(?:vencid|atrasad|retrasad)\w*|fuera de plazo", "tasks_overdue"),
        (r"tareas? (?:en curso|en marcha)", "tasks_in_progress"),
        (r"tareas? (?:abiert|pendient)\w*", "tasks_open"),
        (r"tareas?", "tasks_total"),
        (r"incidencias? reabiert\w*", "issues_reopened"),
        (r"incidencias? (?:altas?|graves?|criticas?)", "issues_high"),
        (r"resolucion|resolver", "issue_resolution_days"),
        (r"incidencias? (?:abiert|pendient)\w*", "issues_open"),
        (r"incidencias?|errores", "issues_total"),
        (r"coste de (?:los )?cambios", "changes_approved_cost"),
        (r"cambios?", "changes_open"),
        (r"decision(?:es)? (?:vencid|atrasad|retrasad)\w*", "decisions_overdue"),
        (r"decision(?:es)?", "decisions_pending"),
        (r"horas? (?:estimad|previst)\w*", "estimated_hours"),
        (r"horas? (?:completad|ganad)\w*|trabajo (?:hecho|completado|terminado)", "earned_work"),
        (r"trabajo total|horas? (?:totales|planificad\w*)|esfuerzo", "planned_work"),
        (r"horas?", "actual_hours"),
        (r"valor ganado|ev", "ev"),
        (r"valor planificado|pv", "pv"),
        (r"presupuesto (?:gastado|consumido|usado|ejecutado)", "ac"),
        (r"cost(?:e|es|o|os)|gast\w*|ac", "ac"),
        (r"presupuesto|bac", "bac"),
        (r"probabilidad de retraso", "delay_probability"),
        (r"desvio|retraso previsto", "forecast_slip_p80"),
        (r"duracion media|tiempo de ciclo", "cycle_time_days"),
        (r"sobre ?asignad\w*|sobrecargad\w*", "overallocated_people"),
        (r"asignacion|dedicacion", "avg_allocation_pct"),
        (r"personas?|equipo|integrantes", "team_size"),
    )
)
# Con qué se compara cada familia si solo se pide «porcentaje de…».
_WHOLES = (
    ("done_", "tasks_done"),
    ("tasks_overdue", "tasks_open"),
    ("tasks_blocked", "tasks_open"),
    ("tasks_unassigned", "tasks_open"),
    ("tasks_", "tasks_total"),
    ("milestones_on_time", "milestones_done"),
    ("milestones_", "milestones_total"),
    ("risks_", "risks_open"),
    ("issues_", "issues_total"),
    ("decisions_overdue", "decisions_pending"),
    ("overallocated", "team_size"),
    ("ac", "bac"),
    ("ev", "bac"),
    ("actual_hours", "estimated_hours"),
    ("earned_work", "planned_work"),
)
# Cuanto menos, mejor.
_BAD = re.compile(
    r"blocked|overdue|unassigned|late|risk|issue|delay|slip|oldest|pending|changes|overallocated|"
    r"cycle|resolution|actual_hours|^ac$"
)
_PERCENT = re.compile(r"\b(?:porcentaje|proporcion|tasa|parte|cuota)\b|%")
_SPLIT = re.compile(
    r"\s+(?:sobre(?: el total de)?|entre|dividid[oa]s? (?:por|entre)|respecto (?:a|al)|frente a|"
    r"por cada|por)\s+|\s*/\s*"
)
_LEAD = re.compile(
    r"^(?:(?:quiero|necesito|crea|cr[eé]ame|dame|un|una|el|la|kpi|indicador|que|mida|medir|"
    r"muestre|calcule|de|del|con)\s+)+",
    re.IGNORECASE,
)


def _match(text: str) -> MetricDef | None:
    catalog = metric_catalog()
    for pattern, key in _PHRASES:
        if pattern.search(text):
            return catalog[key]
    # Quizá se ha escrito el nombre exacto de una métrica.
    words = set(re.findall(r"\w+", text))
    exact = (m for m in catalog.values() if normalize(m.label) in text or m.key in words)
    return next(exact, None)


def _whole(metric: MetricDef) -> MetricDef | None:
    catalog = metric_catalog()
    for prefix, key in _WHOLES:
        if metric.key.startswith(prefix) and key != metric.key:
            return catalog[key]
    return None


def draft_kpi(text: str) -> KpiDraft | None:
    """La fórmula que se deduce de la frase, o None si no se reconoce ninguna métrica."""
    plain = _LEAD.sub("", re.sub(r"[¿?¡!.,;:«»\"]", " ", normalize(text)).strip())
    is_share = bool(_PERCENT.search(plain))
    body = re.sub(r"^(?:de|del|la|el|los|las)\s+", "", _PERCENT.sub("", plain).strip())
    parts = [p for p in _SPLIT.split(body, maxsplit=1) if p.strip()]
    top = _match(parts[0]) if parts else None
    if top is None:
        return None
    bottom = _match(parts[1]) if len(parts) > 1 else None
    if bottom is None and is_share:
        bottom = _whole(top)
    if bottom is None or bottom.key == top.key:
        formula, unit = top.key, top.unit
    elif is_share:
        formula, unit = f"100 * {top.key} / {bottom.key}", "pct"
    else:
        formula = f"{top.key} / {bottom.key}"
        unit = "ratio" if top.unit == bottom.unit else top.unit
    name = _LEAD.sub("", text.strip().rstrip(".?")).strip() or top.label
    detail = f"{top.label} entre {bottom.label.lower()}." if bottom else f"{top.label}."
    return KpiDraft(
        name=f"{name[:1].upper()}{name[1:]}"[:120],
        description=detail,
        formula=formula,
        unit=unit,
        direction="down" if _BAD.search(top.key) else "up",
    )


# ── Con modelo de lenguaje ──────────────────────────────────────────────────
KPI_SCHEMA: JsonSchema = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "description", "formula", "unit", "direction", "target"],
    "properties": {
        "name": {"type": "string"},
        "description": {"type": "string"},
        "formula": {
            "type": "string",
            "description": "Cadena vacía si no se puede calcular con las métricas disponibles.",
        },
        "unit": {"type": "string", "enum": list(UNITS)},
        "direction": {"type": "string", "enum": ["up", "down"]},
        "target": {"type": ["number", "null"]},
    },
}


def _kpi_system() -> str:
    metrics = "\n".join(f"- {m.key}: {m.label} ({m.unit})" for m in metric_catalog().values())
    return f"""\
Conviertes en fórmula el indicador que describe una persona que dirige proyectos.

La fórmula usa solo estas métricas, los operadores + - * / con paréntesis, números y las \
funciones {", ".join(FUNCTION_NAMES)}. `si(condición, a, b)` devuelve a si se cumple y b si no.

{metrics}

- Un porcentaje se escribe multiplicando por 100 y con unidad pct.
- `direction` es up si más es mejor y down si menos es mejor.
- `target` es el objetivo que diga la persona; si no dice ninguno, null.
- `name`: breve, en español. `description`: qué mide y cómo leerlo, en una frase.
- Si lo que pide no se puede calcular con estas métricas, deja `formula` vacía y explica en \
`description` qué dato faltaría."""


async def kpi_with_model(llm: LLMClient, text: str) -> KpiDraft:
    """Pide la fórmula y, si no es válida, la devuelve una vez para que se corrija."""
    messages = [Message("user", text)]
    for _ in range(2):
        session = llm.open(system=_kpi_system(), messages=messages, schema=KPI_SCHEMA)
        reply = Reply(Stop.LENGTH)
        async for part in session.ask():
            if isinstance(part, Reply):
                reply = part
        if reply.stop is Stop.REFUSED:
            raise llm_error("refused")
        if reply.stop is not Stop.DONE:
            continue
        try:
            raw = json.loads(reply.text)
            if not raw.get("formula"):
                raise FormulaError(str(raw.get("description") or "No se puede calcular."))
            draft = KpiDraft.model_validate(raw)
            parse_formula(draft.formula, metric_catalog())
            return draft
        except (json.JSONDecodeError, ValidationError):
            continue
        except FormulaError as exc:
            messages = [
                *messages,
                Message("assistant", reply.text),
                Message("user", f"La fórmula no es válida: {exc} Corrígela."),
            ]
            if not raw.get("formula"):
                raise
    raise llm_error("incomplete")
