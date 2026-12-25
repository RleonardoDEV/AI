"""Interfaz con el proveedor de lenguaje (ADR-010).

Nada fuera de este paquete sabe qué proveedor hay detrás. El bucle de herramientas
lo lleva la aplicación, no el proveedor: así cada llamada pasa por la misma
autorización y cada afirmación por el mismo validador.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, Protocol

JsonSchema = dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    input_schema: JsonSchema


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    # None si el modelo escribió un JSON ilegible.
    arguments: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class Message:
    role: Literal["user", "assistant"]
    text: str


class Stop(StrEnum):
    DONE = "done"
    TOOLS = "tools"
    # La respuesta no cabía: está a medias.
    LENGTH = "length"
    REFUSED = "refused"
    # La salida no cumple el formato pedido. Se descarta; repetir puede funcionar.
    MALFORMED = "malformed"


@dataclass(frozen=True, slots=True)
class Reply:
    """Final de un turno del modelo. Con TOOLS, espera los resultados."""

    stop: Stop
    text: str = ""
    calls: tuple[ToolCall, ...] = ()


class LLMSession(Protocol):
    """Conversación abierta. Guarda su historial en el formato del proveedor."""

    def ask(self) -> AsyncIterator[str | Reply]:
        """Texto según llega y, al final, un único `Reply`."""
        ...

    def add_results(self, results: Sequence[ToolResult]) -> None: ...


class LLMClient(Protocol):
    provider: str

    async def model_name(self) -> str:
        """Nombre del modelo en uso, para mostrarlo junto a cada respuesta."""
        ...

    def open(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        schema: JsonSchema,
        tools: Sequence[ToolSpec] = (),
    ) -> LLMSession: ...

    async def close(self) -> None: ...


class LLMError(Exception):
    """Fallo del proveedor. El mensaje se muestra tal cual a quien pregunta."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


ERRORS: Mapping[str, str] = {
    "auth": "La clave del proveedor de IA no es válida o no tiene permiso para este modelo.",
    "billing": "La cuenta del proveedor de IA no tiene saldo disponible.",
    "model": "El modelo configurado no existe o no está disponible en esta cuenta.",
    "rejected": "El proveedor de IA ha rechazado la petición.",
    "busy": "El proveedor de IA está saturado o ha alcanzado su límite de uso.",
    "unreachable": "No se puede conectar con el proveedor de IA.",
    "refused": "El modelo ha declinado responder a esta petición.",
    "incomplete": "El modelo no ha terminado la respuesta.",
    "slow": "El proveedor de IA tarda demasiado en responder.",
}


def llm_error(code: str) -> LLMError:
    return LLMError(ERRORS[code], code)


async def complete(
    llm: LLMClient, *, system: str, messages: Sequence[Message], schema: JsonSchema
) -> str:
    """JSON de una petición sin herramientas.

    Si la salida no cumple el formato se pide otra vez, una sola.
    """
    for _ in range(2):
        session = llm.open(system=system, messages=messages, schema=schema)
        reply = Reply(Stop.LENGTH)
        async for part in session.ask():
            if isinstance(part, Reply):
                reply = part
        if reply.stop is Stop.REFUSED:
            raise llm_error("refused")
        if reply.stop is Stop.DONE:
            return reply.text
    raise llm_error("incomplete")
