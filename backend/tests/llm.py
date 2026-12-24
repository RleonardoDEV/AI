"""Proveedor de IA de mentira: responde lo que dicta cada prueba."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

from app.llm.base import Message, Reply, Stop, ToolCall, ToolResult, ToolSpec

# Un turno: texto de la respuesta, un final concreto, un fallo o una función que
# decide según lo que hayan devuelto las herramientas.
Turn = str | Reply | Exception | Callable[["FakeSession"], "Turn"]


def answer(*statements: tuple[str, str, list[str]], follow_ups: Sequence[str] = ()) -> str:
    """JSON con el que responde un modelo: (texto, tipo, evidencias)."""
    return json.dumps(
        {
            "statements": [
                {"text": text, "claim_type": claim, "evidence_ids": ids}
                for text, claim, ids in statements
            ],
            "follow_ups": list(follow_ups),
        },
        ensure_ascii=False,
    )


def call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(f"call_{name}", name, arguments)


def tools(*calls: ToolCall) -> Reply:
    return Reply(Stop.TOOLS, calls=calls)


class FakeSession:
    def __init__(self, turns: list[Turn], options: dict[str, Any]) -> None:
        self._turns = turns
        self.options = options
        self.results: list[ToolResult] = []

    @property
    def prompt(self) -> str:
        messages: Sequence[Message] = self.options["messages"]
        return messages[-1].text

    def finding(self, containing: str = "") -> dict[str, Any]:
        """Primera conclusión de las herramientas que contenga ese texto."""
        for result in self.results:
            if not result.is_error:
                for found in json.loads(result.content)["findings"]:
                    if containing in found["text"]:
                        return dict(found)
        raise AssertionError(f"Ninguna herramienta ha dicho «{containing}»")

    def add_results(self, results: Sequence[ToolResult]) -> None:
        self.results.extend(results)

    async def ask(self) -> AsyncIterator[str | Reply]:
        turn: Turn = self._turns.pop(0)
        if callable(turn):
            turn = turn(self)
        if isinstance(turn, Exception):
            raise turn
        if isinstance(turn, Reply):
            for start in range(0, len(turn.text), 9):
                yield turn.text[start : start + 9]
            yield turn
            return
        assert isinstance(turn, str)
        # A trozos que no coinciden con nada, como llega de verdad.
        for start in range(0, len(turn), 9):
            yield turn[start : start + 9]
        yield Reply(Stop.DONE, text=turn)


class FakeLLM:
    provider = "fake"

    def __init__(self, *turns: Turn) -> None:
        self.turns = list(turns)
        self.sessions: list[FakeSession] = []

    async def model_name(self) -> str:
        return "Modelo de prueba"

    def open(
        self,
        *,
        system: str,
        messages: Sequence[Message],
        schema: dict[str, Any],
        tools: Sequence[ToolSpec] = (),
    ) -> FakeSession:
        options = {"system": system, "messages": messages, "schema": schema, "tools": tools}
        session = FakeSession(self.turns, options)
        self.sessions.append(session)
        return session

    async def close(self) -> None: ...
