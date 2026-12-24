"""Clientes de los proveedores contra respuestas grabadas: ninguna sale a la red."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx
import httpx2
import pytest

from app.config import Settings
from app.llm.base import (
    JsonSchema,
    LLMError,
    LLMSession,
    Message,
    Reply,
    Stop,
    ToolResult,
    ToolSpec,
)
from app.llm.claude import ClaudeClient
from app.llm.factory import build_llm
from app.llm.openai_chat import OpenAIChatClient, azure_url

SCHEMA: JsonSchema = {"type": "object", "properties": {}, "additionalProperties": False}
TOOL = ToolSpec("list_tasks", "Tareas.", {"type": "object", "properties": {}})


async def turn(session: LLMSession) -> tuple[str, Reply]:
    """(texto recibido por partes, final)"""
    parts: list[str] = []
    end: Reply | None = None
    async for item in session.ask():
        if isinstance(item, Reply):
            end = item
        else:
            parts.append(item)
    assert end is not None
    return "".join(parts), end


# ── OpenAI y compatibles ────────────────────────────────────────────────────
def chunk(delta: dict[str, Any], finish: str | None = None) -> str:
    return "data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]})


def chat(handler: Callable[[httpx.Request], httpx.Response], **options: Any) -> OpenAIChatClient:
    return OpenAIChatClient(
        "clave", model="modelo", transport=httpx.MockTransport(handler), **options
    )


async def test_openai_streams_text_and_joins_tool_calls() -> None:
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            lines = [
                chunk({"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "list_"}}]}),
                chunk({"tool_calls": [{"index": 0, "function": {"name": "list_tasks"}}]}),
                chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"filter":'}}]}),
                chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"open"}'}}]}),
                chunk({"tool_calls": [{"index": 1, "id": "c2", "function": {"name": "x"}}]}),
                chunk({"tool_calls": [{"index": 1, "function": {"arguments": "{roto"}}]}),
                chunk({}, "tool_calls"),
            ]
        else:
            lines = [chunk({"content": "Ho"}), chunk({"content": "la"}), chunk({}, "stop")]
        return httpx.Response(200, text="\n\n".join([*lines, "data: [DONE]"]) + "\n\n")

    session = chat(handler).open(
        system="Reglas", messages=[Message("user", "¿Qué?")], schema=SCHEMA, tools=[TOOL]
    )
    _, reply = await turn(session)
    assert reply.stop is Stop.TOOLS
    assert [(c.id, c.name, c.arguments) for c in reply.calls] == [
        ("c1", "list_tasks", {"filter": "open"}),
        ("c2", "x", None),
    ]
    session.add_results([ToolResult("c1", "uno"), ToolResult("c2", "dos", is_error=True)])
    text, reply = await turn(session)
    assert (text, reply) == ("Hola", Reply(Stop.DONE, text="Hola"))
    roles = [m["role"] for m in requests[1]["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "tool"]
    assert requests[0]["response_format"]["json_schema"]["strict"] is True


@pytest.mark.parametrize(
    ("status", "code"), [(401, "auth"), (404, "model"), (400, "rejected"), (402, "billing")]
)
async def test_openai_errors_are_explained(status: int, code: str) -> None:
    session = chat(lambda _: httpx.Response(status, text="detalle interno")).open(
        system="", messages=[Message("user", "x")], schema=SCHEMA
    )
    with pytest.raises(LLMError) as caught:
        await turn(session)
    assert caught.value.code == code and "detalle interno" not in caught.value.message


async def test_openai_retries_when_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []

    async def no_wait(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("app.llm.openai_chat.asyncio.sleep", no_wait)
    answers = [httpx.Response(429, headers={"retry-after": "3"}), httpx.Response(503)]

    def handler(_: httpx.Request) -> httpx.Response:
        if answers:
            return answers.pop(0)
        return httpx.Response(200, text=chunk({"content": "ya"}, "stop") + "\n\n")

    session = chat(handler).open(system="", messages=[Message("user", "x")], schema=SCHEMA)
    assert (await turn(session))[0] == "ya"
    assert waits == [3.0, 2.0]


async def test_openai_refusal_and_cut() -> None:
    for delta, finish, stop in (
        ({"refusal": "no"}, "stop", Stop.REFUSED),
        ({}, "content_filter", Stop.REFUSED),
        ({"content": "a"}, "length", Stop.LENGTH),
    ):
        body = chunk(delta, finish) + "\n\n"
        session = chat(lambda _, body=body: httpx.Response(200, text=body)).open(  # type: ignore[misc]
            system="", messages=[Message("user", "x")], schema=SCHEMA
        )
        assert (await turn(session))[1].stop is stop


async def test_azure_uses_its_own_address_and_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=chunk({"content": "ok"}, "stop") + "\n\n")

    client = chat(handler, base_url="https://empresa.openai.azure.com/", is_azure=True)
    await turn(client.open(system="", messages=[Message("user", "x")], schema=SCHEMA))
    assert str(seen[0].url) == "https://empresa.openai.azure.com/openai/v1/chat/completions"
    assert seen[0].headers["api-key"] == "clave" and "authorization" not in seen[0].headers
    assert azure_url("https://a/openai/v1/") == "https://a/openai/v1"


# ── Claude ──────────────────────────────────────────────────────────────────
def model(id_: str, line: str, created: str, *, structured: bool = True) -> dict[str, Any]:
    yes = {"supported": True}
    return {
        "type": "model",
        "id": id_,
        "display_name": id_.title(),
        "created_at": created,
        "line": line,
        "lifecycle": "active",
        "max_input_tokens": 200_000,
        "max_tokens": 32_000,
        "capabilities": {
            "batch": yes,
            "citations": yes,
            "code_execution": yes,
            "context_management": {**yes},
            "effort": {**yes, "low": yes, "medium": yes, "high": yes, "max": yes, "xhigh": yes},
            "image_input": yes,
            "pdf_input": yes,
            "structured_outputs": {"supported": structured},
            "thinking": {**yes, "types": {"adaptive": yes, "enabled": yes}},
        },
    }


MODELS = [
    model("prudente-1", "sonnet", "2026-10-01T00:00:00Z"),
    model("grande-1", "opus", "2026-01-01T00:00:00Z"),
    model("grande-2", "opus", "2026-06-01T00:00:00Z"),
    model("grande-3", "opus", "2026-09-01T00:00:00Z", structured=False),
    model("otra", "haiku", "2026-11-01T00:00:00Z"),
]


def event(name: str, **data: Any) -> str:
    return f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n"


def claude_stream(blocks: list[dict[str, Any]], stop: str) -> str:
    """Respuesta por partes con los bloques indicados."""
    usage = {"input_tokens": 10, "output_tokens": 1}
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "grande-2",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": usage,
    }
    out = event("message_start", message=message)
    for index, block in enumerate(blocks):
        if block["type"] == "text":
            start = {"type": "text", "text": ""}
            deltas = [{"type": "text_delta", "text": t} for t in block["parts"]]
        else:
            start = {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}
            deltas = [{"type": "input_json_delta", "partial_json": t} for t in block["parts"]]
        out += event("content_block_start", index=index, content_block=start)
        for delta in deltas:
            out += event("content_block_delta", index=index, delta=delta)
        out += event("content_block_stop", index=index)
    delta = {"stop_reason": stop, "stop_sequence": None}
    out += event("message_delta", delta=delta, usage={"output_tokens": 5})
    return out + event("message_stop")


class Recorder:
    """Transporte que responde lo grabado y guarda lo que se envía."""

    def __init__(self, *streams: str | int) -> None:
        self.streams = list(streams)
        self.sent: list[dict[str, Any]] = []
        self.listed = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            self.listed += 1
            page = {"data": MODELS, "has_more": False, "first_id": "a", "last_id": "b"}
            return httpx2.Response(200, json=page)
        self.sent.append(json.loads(request.content))
        found = self.streams.pop(0)
        if isinstance(found, int):
            body = {"type": "error", "error": {"type": "x", "message": "detalle interno"}}
            return httpx2.Response(found, json=body)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=found)


def claude(recorder: Recorder, **options: Any) -> ClaudeClient:
    client = ClaudeClient("clave", **options)
    client.sdk = anthropic.AsyncAnthropic(
        api_key="clave",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(recorder)),
    )
    return client


async def test_claude_picks_the_newest_suitable_model_once() -> None:
    recorder = Recorder()
    client = claude(recorder)
    assert await client.model_name() == "Grande-2"
    assert await client.model_name() == "Grande-2"
    assert recorder.listed == 1


async def test_claude_consults_and_answers() -> None:
    recorder = Recorder(
        claude_stream(
            [
                {"type": "text", "parts": ["Voy a mirarlo."]},
                {
                    "type": "tool_use",
                    "id": "t1",
                    "name": "list_tasks",
                    "parts": ['{"filter"', ':"open"}'],
                },
            ],
            "tool_use",
        ),
        claude_stream([{"type": "text", "parts": ["Ho", "la"]}], "end_turn"),
    )
    session = claude(recorder).open(
        system="Reglas", messages=[Message("user", "¿Qué?")], schema=SCHEMA, tools=[TOOL]
    )
    _, reply = await turn(session)
    assert reply.stop is Stop.TOOLS
    assert [(c.id, c.arguments) for c in reply.calls] == [("t1", {"filter": "open"})]
    session.add_results([ToolResult("t1", "uno")])
    text, reply = await turn(session)
    assert (text, reply.text, reply.stop) == ("Hola", "Hola", Stop.DONE)

    first, second = recorder.sent
    assert first["system"] == "Reglas" and first["max_tokens"] == 32_000
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert first["thinking"] == {"type": "adaptive"} and first["stream"] is True
    assert "tool_choice" not in first and "temperature" not in first
    # El historial solo crece: lo enviado antes no se reescribe.
    assert second["messages"][: len(first["messages"])] == first["messages"]
    assert [b["type"] for b in second["messages"][-1]["content"]] == ["tool_result"]


@pytest.mark.parametrize(
    ("reason", "stop"),
    [
        ("refusal", Stop.REFUSED),
        ("max_tokens", Stop.LENGTH),
        ("schema_enforcement_failed", Stop.MALFORMED),
        ("algo_nuevo", Stop.LENGTH),
    ],
)
async def test_claude_other_endings(reason: str, stop: Stop) -> None:
    recorder = Recorder(claude_stream([{"type": "text", "parts": ["a"]}], reason))
    session = claude(recorder).open(system="", messages=[Message("user", "x")], schema=SCHEMA)
    assert (await turn(session))[1] == Reply(stop)


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "auth"), (403, "auth"), (404, "model"), (429, "busy"), (529, "busy"), (400, "rejected")],
)
async def test_claude_errors_are_explained(status: int, code: str) -> None:
    session = claude(Recorder(status)).open(
        system="", messages=[Message("user", "x")], schema=SCHEMA
    )
    with pytest.raises(LLMError) as caught:
        await turn(session)
    assert caught.value.code == code and "detalle interno" not in caught.value.message


# ── Elección ────────────────────────────────────────────────────────────────
def test_provider_is_chosen_by_configuration() -> None:
    def built(**values: Any) -> Any:
        return build_llm(Settings(_env_file=None, llm_api_key="clave", **values))

    assert built(llm_provider="local") is None
    assert built(llm_provider="anthropic").provider == "anthropic"
    assert built(llm_provider="openai", llm_model_synthesis="m").provider == "openai"
    azure = built(
        llm_provider="azure_openai", llm_model_synthesis="m", llm_base_url="https://a.example"
    )
    assert azure.provider == "azure_openai"
