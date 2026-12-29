"""De una frase a un KPI: «porcentaje de tareas bloqueadas» → 100 * tasks_blocked / tasks_open.

La fórmula, la escriba el modelo o este módulo, pasa por el mismo evaluador cerrado
que las que escriben las personas.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, ValidationError

from app.assistant.kpi_words import read_kpi
from app.intelligence.kpi.catalog import UNITS
from app.intelligence.kpi.formula import FUNCTION_NAMES, FormulaError, parse_formula
from app.intelligence.kpi.metrics import metric_catalog
from app.llm.base import JsonSchema, LLMClient, Message, complete, llm_error


class KpiDraft(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=600)
    # Vacía si no se puede calcular con las métricas que hay: `description` dice por qué.
    formula: str = Field(max_length=400)
    unit: str
    direction: str
    target: float | None = None


# ── Sin proveedor ───────────────────────────────────────────────────────────
_LEAD = re.compile(
    r"^(?:(?:quiero|necesito|me gustar[ií]a|crea(?:r|me)?|cr[eé]ame|dame|un|una|el|la|los|las|kpi|"
    r"indicador|que|mida|medir|saber|ver|muestre|calcule|de|del|con)\s+)+",
    re.IGNORECASE,
)


def draft_kpi(text: str) -> KpiDraft:
    """La fórmula que dice la frase. Lanza `NotUnderstoodError` si no se sabe leer entera."""
    reading = read_kpi(text)
    name = _LEAD.sub("", re.sub(r"\s+", " ", reading.text).strip(" .?¿,;:")) or reading.description
    return KpiDraft(
        name=f"{name[:1].upper()}{name[1:]}"[:120],
        description=reading.description,
        formula=reading.formula,
        unit=reading.unit,
        direction="down" if reading.less_is_better else "up",
        target=reading.target,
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
        answer = await complete(llm, system=_kpi_system(), messages=messages, schema=KPI_SCHEMA)
        try:
            draft = KpiDraft.model_validate_json(answer)
        except ValidationError as exc:
            raise llm_error("incomplete") from exc
        if not draft.formula:
            raise FormulaError(draft.description or "No se puede calcular.")
        try:
            parse_formula(draft.formula, metric_catalog())
            return draft
        except FormulaError as exc:
            messages = [
                *messages,
                Message("assistant", answer),
                Message("user", f"La fórmula no es válida: {exc} Corrígela."),
            ]
    raise llm_error("incomplete")
