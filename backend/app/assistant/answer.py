"""Qué puede afirmar el copiloto y cómo se comprueba antes de mostrarlo (ADR-008)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app.assistant.figures import unsupported
from app.intelligence.evidence import EvidenceLedger
from app.llm.base import JsonSchema
from app.schemas.domain import ClaimType

NO_ANSWER = "No dispongo de información suficiente para responder a esto."
MAX_STATEMENTS = 20
MAX_TEXT = 1200

_CLAIMS = [c.value for c in ClaimType]

ANSWER_SCHEMA: JsonSchema = {
    "type": "object",
    "additionalProperties": False,
    "required": ["statements", "follow_ups"],
    "properties": {
        "statements": {
            "type": "array",
            "description": "La respuesta, una afirmación por elemento. La primera responde.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text", "claim_type", "evidence_ids"],
                "properties": {
                    "text": {"type": "string"},
                    "claim_type": {"type": "string", "enum": _CLAIMS},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "follow_ups": {
            "type": "array",
            "description": "Hasta tres preguntas breves para seguir, escritas como las haría "
            "quien pregunta.",
            "items": {"type": "string"},
        },
    },
}


class Draft(BaseModel):
    """Afirmación tal como la escribe un motor, sin comprobar."""

    text: str
    claim_type: ClaimType
    evidence_ids: list[str] = Field(default_factory=list)


class Statement(Draft):
    """Afirmación comprobada: es lo único que llega a la pantalla."""

    # Cifras que no aparecen en la evidencia citada. Se señalan junto al texto.
    unverified: list[str] = Field(default_factory=list)


_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL = re.compile(r"\b(?:https?|ftp|data|javascript):\S+", re.IGNORECASE)
_TAG = re.compile(r"<[^<>]{1,200}>")
_MARKS = re.compile(r"\*\*|__|`|^#+\s*|^\s*[-*•]\s+", re.MULTILINE)


def plain_text(text: str) -> str:
    """Sin enlaces, imágenes ni marcas.

    Una imagen remota es la vía clásica para sacar datos: basta con mostrarla para
    que la dirección, con el dato dentro, llegue a un tercero (docs/04 §3).
    """
    text = _LINK.sub(r"\1", _IMAGE.sub(r"\1", text))
    text = _MARKS.sub("", _TAG.sub("", _URL.sub("", text)))
    return re.sub(r"[ \t]{2,}", " ", text).strip()[:MAX_TEXT]


def _claim(draft: Draft, cited: set[ClaimType]) -> ClaimType:
    """Presentar una predicción como un hecho es el error más caro: se corrige."""
    claim = draft.claim_type
    if claim is ClaimType.FACT:
        for weaker in (ClaimType.PREDICTION, ClaimType.INFERENCE, ClaimType.RECOMMENDATION):
            if weaker in cited:
                return weaker
    if claim is ClaimType.PREDICTION and ClaimType.PREDICTION not in cited:
        return ClaimType.INFERENCE
    return claim


def verify(draft: Draft, ledger: EvidenceLedger) -> Statement | None:
    """La afirmación que se puede mostrar, o None si no se sostiene.

    1. Cita algo que no existe → fuera.
    2. No cita nada → fuera, salvo que sea una recomendación.
    3. Tiene cifras que no están en lo que cita → se muestra señalada.
    """
    text = plain_text(draft.text)
    ids = list(dict.fromkeys(draft.evidence_ids))
    evidence = ledger.subset(ids)
    if not text or len(evidence) != len(ids):
        return None
    if not evidence and draft.claim_type is not ClaimType.RECOMMENDATION:
        return None
    return Statement(
        text=text,
        claim_type=_claim(draft, {e.claim_type for e in evidence}),
        evidence_ids=ids,
        unverified=unsupported(text, evidence),
    )


def to_draft(raw: Any) -> Draft | None:
    try:
        return Draft.model_validate(raw)
    except ValidationError:
        return None


class StatementStream:
    """Entrega cada afirmación en cuanto su JSON está completo.

    Así la respuesta aparece según se escribe sin enseñar nunca texto a medias,
    que todavía no se ha podido comprobar.
    """

    _START = re.compile(r'"statements"\s*:\s*\[')

    def __init__(self) -> None:
        self._buffer = ""
        self._cursor: int | None = None
        self.count = 0

    def feed(self, delta: str) -> list[Any]:
        self._buffer += delta
        if self._cursor is None:
            start = self._START.search(self._buffer)
            if start is None:
                return []
            self._cursor = start.end()
        found: list[Any] = []
        decoder = json.JSONDecoder()
        while True:
            position = self._cursor
            while position < len(self._buffer) and self._buffer[position] in " \t\r\n,":
                position += 1
            try:
                item, self._cursor = decoder.raw_decode(self._buffer, position)
            except json.JSONDecodeError:
                return found
            self.count += 1
            found.append(item)


def parse_answer(text: str) -> tuple[list[Any], list[str]] | None:
    """(afirmaciones, preguntas para seguir) de la respuesta completa."""
    data: Any = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Si otro modelo ha retomado la respuesta puede haber un intento a medias delante.
        start = max(text.rfind('{"statements"'), text.rfind('{ "statements"'))
        if start > 0:
            try:
                data, _ = json.JSONDecoder().raw_decode(text, start)
            except json.JSONDecodeError:
                return None
    if not isinstance(data, dict) or not isinstance(data.get("statements"), list):
        return None
    follow_ups = [plain_text(f)[:160] for f in data.get("follow_ups") or () if isinstance(f, str)]
    return data["statements"], [f for f in follow_ups if f][:3]


def as_text(statements: Sequence[Statement]) -> str:
    return "\n".join(s.text for s in statements) or NO_ANSWER
