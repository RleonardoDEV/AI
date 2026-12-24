"""Claude, con el SDK oficial de Anthropic.

El identificador del modelo no aparece aquí: es configuración, y si falta se
elige de la lista que publica el proveedor.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, cast

import anthropic
import structlog
from anthropic.types import ModelInfo

from app.llm.base import (
    JsonSchema,
    LLMError,
    LLMSession,
    Message,
    Reply,
    Stop,
    ToolCall,
    ToolResult,
    ToolSpec,
    llm_error,
)

log = structlog.get_logger(__name__)

# Familias que se consideran al elegir modelo, por orden de preferencia.
PREFERRED_LINES = ("opus", "sonnet")
MAX_TOKENS = 64_000
TIMEOUT_SECONDS = 300.0
# Si un clasificador declina la petición, el proveedor la repite con el modelo
# alternativo que tenga previsto. Es una falsa alarma habitual con riesgos de
# seguridad o de salud laboral, y sin esto la pregunta quedaría sin respuesta.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_STOPS = {
    "end_turn": Stop.DONE,
    "stop_sequence": Stop.DONE,
    "tool_use": Stop.TOOLS,
    "max_tokens": Stop.LENGTH,
    "model_context_window_exceeded": Stop.LENGTH,
    "refusal": Stop.REFUSED,
    "schema_enforcement_failed": Stop.MALFORMED,
}


@dataclass(frozen=True, slots=True)
class _Model:
    id: str
    label: str
    max_tokens: int = MAX_TOKENS
    has_effort: bool = True
    has_adaptive_thinking: bool = True


def _describe(info: ModelInfo) -> _Model:
    caps = info.capabilities
    return _Model(
        id=info.id,
        label=info.display_name,
        max_tokens=min(MAX_TOKENS, info.max_tokens or MAX_TOKENS),
        has_effort=caps is None or (caps.effort.supported and caps.effort.medium.supported),
        has_adaptive_thinking=caps is None or caps.thinking.types.adaptive.supported,
    )


def pick_model(models: Sequence[ModelInfo]) -> ModelInfo | None:
    """El más reciente de la primera familia preferida que admita salida estructurada."""
    usable = [
        m
        for m in models
        if m.lifecycle == "active"
        and (m.capabilities is None or m.capabilities.structured_outputs.supported)
    ]
    for line in PREFERRED_LINES:
        if found := [m for m in usable if m.line == line]:
            return max(found, key=lambda m: m.created_at)
    return None


def _translate(exc: anthropic.AnthropicError) -> LLMError:
    status = getattr(exc, "status_code", None)
    match exc:
        case anthropic.AuthenticationError() | anthropic.PermissionDeniedError():
            code = "auth"
        case anthropic.NotFoundError():
            code = "model"
        case anthropic.RateLimitError():
            code = "busy"
        case anthropic.APIStatusError() if exc.status_code == 402:
            code = "billing"
        case anthropic.APIStatusError() if exc.status_code >= 500:
            code = "busy"
        case anthropic.APIStatusError():
            code = "rejected"
        case _:
            code = "unreachable"
    # Sin el mensaje original: puede citar fragmentos de la petición.
    log.warning("llm.failed", provider="anthropic", error=type(exc).__name__, status=status)
    return llm_error(code)


def _replayable(content: Sequence[Any]) -> list[Any]:
    """Contenido que se devuelve al proveedor, según sus reglas.

    Tal cual, salvo si a mitad de respuesta cambió de modelo: entonces el
    razonamiento y las llamadas anteriores al cambio no se pueden reenviar.
    """
    last = max((i for i, b in enumerate(content) if b.type == "fallback"), default=-1)
    return [b for i, b in enumerate(content) if i >= last or b.type in ("text", "fallback")]


def _answer_text(content: Sequence[Any]) -> str:
    texts = [b.text for b in content if b.type == "text"]
    if any(b.type == "fallback" for b in content):
        # El modelo alternativo sigue escribiendo donde se quedó el primero.
        return "".join(texts)
    return texts[-1] if texts else ""


class ClaudeSession:
    def __init__(
        self,
        client: ClaudeClient,
        system: str,
        messages: Sequence[Message],
        schema: JsonSchema,
        tools: Sequence[ToolSpec],
    ) -> None:
        self._client = client
        self._system = system
        self._schema = schema
        self._tools = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
                **({} if client.is_gateway else {"eager_input_streaming": True}),
            }
            for t in tools
        ]
        self._messages: list[dict[str, Any]] = [
            {"role": m.role, "content": m.text} for m in messages
        ]

    def add_results(self, results: Sequence[ToolResult]) -> None:
        # Todos en un único mensaje: separados, el modelo deja de pedir en paralelo.
        self._messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in results
                ],
            }
        )

    def _request(self, model: _Model) -> dict[str, Any]:
        output: dict[str, Any] = {"format": {"type": "json_schema", "schema": self._schema}}
        if model.has_effort:
            output["effort"] = "medium"
        request: dict[str, Any] = {
            "model": model.id,
            "max_tokens": model.max_tokens,
            "system": self._system,
            "messages": self._messages,
            "output_config": output,
            "cache_control": {"type": "ephemeral"},
        }
        if self._tools:
            request["tools"] = self._tools
        if model.has_adaptive_thinking:
            request["thinking"] = {"type": "adaptive"}
        if not self._client.is_gateway:
            request["betas"] = [FALLBACK_BETA]
            request["fallbacks"] = "default"
        return request

    async def ask(self) -> AsyncIterator[str | Reply]:
        model = await self._client.model()
        try:
            async with self._client.sdk.beta.messages.stream(**self._request(model)) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield event.text
                final = await stream.get_final_message()
        except ValueError:
            # El SDK no ha podido leer el JSON de una llamada: no hay turno que conservar.
            yield Reply(Stop.MALFORMED)
            return
        except anthropic.AnthropicError as exc:
            raise _translate(exc) from exc

        usage = final.usage
        log.info(
            "llm.turn",
            provider="anthropic",
            model=final.model,
            stop=final.stop_reason,
            input_tokens=usage.input_tokens,
            cached_tokens=usage.cache_read_input_tokens,
            output_tokens=usage.output_tokens,
        )
        stop = _STOPS.get(final.stop_reason or "", Stop.LENGTH)
        if stop not in (Stop.DONE, Stop.TOOLS):
            yield Reply(stop)
            return
        content = _replayable(final.content)
        self._messages.append({"role": "assistant", "content": content})
        yield Reply(
            stop,
            text=_answer_text(content),
            calls=tuple(
                ToolCall(b.id, b.name, b.input if isinstance(b.input, dict) else None)
                for b in content
                if b.type == "tool_use"
            ),
        )


class ClaudeClient:
    provider = "anthropic"

    def __init__(self, api_key: str, *, model: str = "", base_url: str = "") -> None:
        self.sdk = anthropic.AsyncAnthropic(
            api_key=api_key,
            base_url=base_url or None,
            timeout=TIMEOUT_SECONDS,
            max_retries=2,
        )
        # Una pasarela propia puede no admitir las opciones más recientes.
        self.is_gateway = bool(base_url)
        self._configured = model
        self._model: _Model | None = None
        self._lock = asyncio.Lock()

    async def _resolve(self) -> _Model:
        if self._configured:
            try:
                return _describe(await self.sdk.models.retrieve(self._configured))
            except (anthropic.NotFoundError, anthropic.BadRequestError):
                if not self.is_gateway:
                    raise
                return _Model(self._configured, self._configured)
        found = pick_model([m async for m in self.sdk.models.list(limit=100)])
        if found is None:
            raise llm_error("model")
        log.info("llm.model_selected", provider=self.provider, model=found.id)
        return _describe(found)

    async def model(self) -> _Model:
        async with self._lock:
            if self._model is None:
                try:
                    self._model = await self._resolve()
                except anthropic.AnthropicError as exc:
                    raise _translate(exc) from exc
            return self._model

    async def model_name(self) -> str:
        return (await self.model()).label

    def open(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        schema: JsonSchema,
        tools: Sequence[ToolSpec] = (),
    ) -> LLMSession:
        return cast(LLMSession, ClaudeSession(self, system, messages, schema, tools))

    async def close(self) -> None:
        await self.sdk.close()
