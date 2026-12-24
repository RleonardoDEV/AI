"""OpenAI, Azure OpenAI y servidores compatibles, por Chat Completions.

Es el dialecto que hablan también los servidores propios (Ollama, vLLM…), así que
con LLM_BASE_URL se puede usar un modelo que no salga de la red de la empresa.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any, cast

import httpx
import structlog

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

OPENAI_URL = "https://api.openai.com/v1"
TIMEOUT = httpx.Timeout(300.0, connect=15.0)
RETRIES = 2

_STOPS = {
    "stop": Stop.DONE,
    "tool_calls": Stop.TOOLS,
    "length": Stop.LENGTH,
    "content_filter": Stop.REFUSED,
}
_STATUS_CODES = {401: "auth", 402: "billing", 403: "auth", 404: "model", 429: "busy"}


def azure_url(base_url: str) -> str:
    """Acepta la dirección del recurso o la de su API v1."""
    base = base_url.rstrip("/")
    return base if base.endswith("/v1") else f"{base}/openai/v1"


def _status_error(status: int) -> LLMError:
    code = _STATUS_CODES.get(status, "busy" if status >= 500 else "rejected")
    log.warning("llm.failed", provider="openai", status=status)
    return llm_error(code)


def _arguments(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


class ChatSession:
    def __init__(
        self,
        client: OpenAIChatClient,
        system: str,
        messages: Sequence[Message],
        schema: JsonSchema,
        tools: Sequence[ToolSpec],
    ) -> None:
        self._client = client
        self._messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            *({"role": m.role, "content": m.text} for m in messages),
        ]
        self._options: dict[str, Any] = {
            "stream": True,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        }
        if tools:
            self._options["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    },
                }
                for t in tools
            ]

    def add_results(self, results: Sequence[ToolResult]) -> None:
        self._messages.extend(
            {"role": "tool", "tool_call_id": r.call_id, "content": r.content} for r in results
        )

    async def ask(self) -> AsyncIterator[str | Reply]:
        text: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        finish: str | None = None
        refused = False
        async for chunk in self._client.stream({"messages": self._messages, **self._options}):
            for choice in chunk.get("choices") or ():
                delta = choice.get("delta") or {}
                refused = refused or bool(delta.get("refusal"))
                finish = choice.get("finish_reason") or finish
                for part in delta.get("tool_calls") or ():
                    call = calls.setdefault(part["index"], {"id": "", "name": "", "arguments": ""})
                    function = part.get("function") or {}
                    call["id"] = part.get("id") or call["id"]
                    call["name"] = function.get("name") or call["name"]
                    call["arguments"] += function.get("arguments") or ""
                if content := delta.get("content"):
                    text.append(content)
                    yield content

        stop = Stop.REFUSED if refused else _STOPS.get(finish or "", Stop.LENGTH)
        if stop is Stop.DONE and calls:
            # Algunos servidores compatibles cierran con «stop» aunque pidan herramientas.
            stop = Stop.TOOLS
        if stop not in (Stop.DONE, Stop.TOOLS):
            yield Reply(stop)
            return
        answer = "".join(text)
        ordered = [calls[i] for i in sorted(calls)]
        message: dict[str, Any] = {"role": "assistant", "content": answer or None}
        if ordered:
            message["tool_calls"] = [
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
                }
                for c in ordered
            ]
        self._messages.append(message)
        yield Reply(
            stop,
            text=answer,
            calls=tuple(ToolCall(c["id"], c["name"], _arguments(c["arguments"])) for c in ordered),
        )


class OpenAIChatClient:
    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        base_url: str = "",
        is_azure: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider = "azure_openai" if is_azure else "openai"
        self._model = model
        self._http = httpx.AsyncClient(
            base_url=azure_url(base_url) if is_azure else (base_url.rstrip("/") or OPENAI_URL),
            headers={"api-key": api_key} if is_azure else {"authorization": f"Bearer {api_key}"},
            timeout=TIMEOUT,
            transport=transport,
        )

    async def model_name(self) -> str:
        return self._model

    async def stream(self, body: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        request = {"model": self._model, **body}
        for attempt in range(RETRIES + 1):
            try:
                async with self._http.stream("POST", "/chat/completions", json=request) as response:
                    status = response.status_code
                    if status == 200:
                        async for line in response.aiter_lines():
                            data = line.removeprefix("data:").strip()
                            if line.startswith("data:") and data != "[DONE]":
                                yield json.loads(data)
                        return
                    if status not in (429, 500, 502, 503, 504) or attempt == RETRIES:
                        raise _status_error(status)
                    wait = response.headers.get("retry-after", "")
            except (httpx.HTTPError, json.JSONDecodeError) as exc:
                # Con la respuesta ya empezada no se repite: se duplicaría el texto.
                log.warning("llm.failed", provider=self.provider, error=type(exc).__name__)
                raise llm_error("unreachable") from exc
            await asyncio.sleep(min(float(wait), 20.0) if wait.isdigit() else 2.0**attempt)

    def open(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        schema: JsonSchema,
        tools: Sequence[ToolSpec] = (),
    ) -> LLMSession:
        return cast(LLMSession, ChatSession(self, system, messages, schema, tools))

    async def close(self) -> None:
        await self._http.aclose()
