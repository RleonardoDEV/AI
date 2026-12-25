"""De la pregunta a la respuesta: qué se consulta, qué se comprueba y qué se muestra.

Hay dos motores con las mismas herramientas y el mismo validador. Con proveedor de
IA, el modelo decide qué consultar y redacta. Sin él, o si falla antes de haber
dicho nada, responde el motor incluido.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any, Literal

import structlog

from app import formatting as fmt
from app.assistant import tools as _catalog  # noqa: F401 - da de alta las herramientas
from app.assistant.answer import (
    ANSWER_SCHEMA,
    MAX_STATEMENTS,
    NO_ANSWER,
    Draft,
    Statement,
    StatementStream,
    parse_answer,
    to_draft,
    verify,
)
from app.assistant.local import NOT_UNDERSTOOD, STARTERS, plan_answer
from app.assistant.prompts import (
    CHART_SYSTEM,
    NO_MORE_CALLS,
    SYSTEM,
    UNREADABLE_CALL,
    user_prompt,
)
from app.assistant.reading import read
from app.assistant.toolbox import TOOLS, ChartItem, Toolbox, ToolInputError, call_tool
from app.llm.base import (
    LLMClient,
    LLMError,
    LLMSession,
    Message,
    Reply,
    Stop,
    ToolCall,
    ToolResult,
    llm_error,
)

log = structlog.get_logger(__name__)

LOCAL_ENGINE = "local"
MAX_ROUNDS = 8
MAX_CALLS = 24
# Una respuesta que tarda más ya no le sirve a nadie.
TIME_LIMIT = 240.0

EventName = Literal[
    "step", "statement", "chart", "proposal", "note", "notice", "reset", "follow_ups"
]
Emit = Callable[[EventName, Any], None]


@dataclass(slots=True)
class Step:
    """Consulta que se está haciendo, para que se vea en qué anda."""

    id: str
    label: str
    status: Literal["running", "done", "error"] = "running"


@dataclass(slots=True)
class Answer:
    """Lo que se ha dicho. Es lo que se guarda, también si se corta a medias."""

    engine: str = LOCAL_ENGINE
    statements: list[Statement] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    follow_ups: list[str] = field(default_factory=list)
    # Texto que no sale de los datos: ayuda, o que no hay respuesta.
    note: str | None = None
    # Aviso sobre cómo se ha respondido: proveedor caído, respuesta cortada…
    notice: str | None = None
    # Afirmaciones que no se han podido sostener y no se muestran.
    discarded: int = 0


class _Run:
    """Una respuesta en curso."""

    def __init__(self, box: Toolbox, emit: Emit, answer: Answer) -> None:
        self.box = box
        self.emit = emit
        self.answer = answer
        self._charts = 0
        self._proposals = 0

    # ── Afirmaciones ────────────────────────────────────────────────────
    def say(self, draft: Draft | None) -> bool:
        """Muestra una afirmación si se sostiene."""
        if len(self.answer.statements) >= MAX_STATEMENTS:
            return False
        statement = verify(draft, self.box.ledger) if draft else None
        if statement is None:
            self.answer.discarded += 1
            return False
        self.answer.statements.append(statement)
        self.emit("statement", statement)
        return True

    def restart(self) -> None:
        """Lo mostrado hasta ahora no vale: se retira."""
        if self.answer.statements:
            self.emit("reset", None)
        self.answer.statements = []
        self.answer.discarded = 0

    def note(self, text: str, follow_ups: Sequence[str] = ()) -> None:
        self.answer.note = text
        self.emit("note", text)
        self.suggest(follow_ups)

    def notice(self, text: str) -> None:
        self.answer.notice = text
        self.emit("notice", text)

    def suggest(self, questions: Sequence[str]) -> None:
        if questions:
            self.answer.follow_ups = list(questions)[:3]
            self.emit("follow_ups", self.answer.follow_ups)

    # ── Herramientas ────────────────────────────────────────────────────
    def begin(self, tool: str, step_id: str) -> Step:
        found = TOOLS.get(tool)
        step = Step(step_id, found.label if found else "Consultando")
        self.answer.steps.append(step)
        self.emit("step", step)
        return step

    def end(self, step: Step, *, failed: bool = False) -> None:
        step.status = "error" if failed else "done"
        self.emit("step", step)

    def show_extras(self) -> None:
        """Gráficos y propuestas que han preparado las herramientas."""
        for chart in self.box.charts[self._charts :]:
            self.emit("chart", chart)
        for proposal in self.box.proposals[self._proposals :]:
            self.emit("proposal", proposal)
        self._charts, self._proposals = len(self.box.charts), len(self.box.proposals)


# ── Motor incluido ──────────────────────────────────────────────────────────
async def _answer_locally(run: _Run, question: str) -> None:
    box = run.box
    run.answer.engine = LOCAL_ENGINE
    reading = await read(box, question)
    plan = plan_answer(reading)
    if plan.say is not None:
        run.note(plan.say, plan.follow_ups)
        return
    problem: str | None = None
    for number, planned in enumerate(plan.steps, start=1):
        step = run.begin(planned.tool, f"s{number}")
        try:
            output = await call_tool(box, planned.tool, planned.args)
        except ToolInputError as exc:
            run.end(step, failed=True)
            problem = str(exc)
            continue
        run.end(step)
        run.show_extras()
        if plan.is_guess and not box.excerpts:
            run.note(NOT_UNDERSTOOD, STARTERS)
            return
        for found in output.findings[planned.skip : planned.stop]:
            run.say(
                Draft(
                    text=found.text,
                    claim_type=found.claim_type,
                    evidence_ids=list(found.evidence_ids),
                )
            )
    if not run.answer.statements:
        run.note(problem or NO_ANSWER, plan.follow_ups or STARTERS)
        return
    if problem:
        run.notice(problem)
    elif plan.skipped:
        missed = fmt.join([f"«{text[:80]}»" for text in plan.skipped])
        run.notice(f"No he sabido interpretar {missed}. Pídelo por separado.")
    run.suggest(plan.follow_ups)


# ── Con modelo de lenguaje ──────────────────────────────────────────────────
async def _ask(run: _Run, session: LLMSession) -> Reply:
    """Un turno del modelo, mostrando cada afirmación en cuanto está completa."""
    stream = StatementStream()
    reply = Reply(Stop.LENGTH)
    # `aclosing` corta la petición al proveedor si quien pregunta se ha ido.
    async with aclosing(session.ask()) as parts:  # type: ignore[type-var]
        async for part in parts:
            if isinstance(part, Reply):
                reply = part
                continue
            for raw in stream.feed(part):
                run.say(to_draft(raw))
    return reply


async def _call(run: _Run, calls: Sequence[ToolCall], *, allowed: bool) -> list[ToolResult]:
    async def one(call: ToolCall, step: Step) -> ToolResult:
        if call.arguments is None:
            run.end(step, failed=True)
            return ToolResult(call.id, UNREADABLE_CALL, is_error=True)
        try:
            output = await call_tool(run.box, call.name, call.arguments)
        except ToolInputError as exc:
            run.end(step, failed=True)
            return ToolResult(call.id, str(exc), is_error=True)
        run.end(step)
        return ToolResult(call.id, output.for_model())

    if not allowed:
        return [ToolResult(c.id, NO_MORE_CALLS, is_error=True) for c in calls]
    started = [(c, run.begin(c.name, c.id)) for c in calls]
    results = await asyncio.gather(*(one(c, s) for c, s in started))
    run.show_extras()
    return list(results)


def _finish(run: _Run, reply: Reply) -> None:
    """La respuesta completa manda sobre lo que se fue mostrando."""
    if reply.stop is Stop.LENGTH:
        if not run.answer.statements:
            raise llm_error("incomplete")
        run.notice("La respuesta era demasiado larga y se ha cortado.")
        return
    parsed = parse_answer(reply.text)
    if parsed is None:
        raise llm_error("incomplete")
    drafts, follow_ups = parsed
    final = [s for raw in drafts if (d := to_draft(raw)) and (s := verify(d, run.box.ledger))]
    if final[:MAX_STATEMENTS] != run.answer.statements:
        run.restart()
        for raw in drafts:
            run.say(to_draft(raw))
    if not run.answer.statements:
        run.note(NO_ANSWER)
    run.suggest(follow_ups)


async def _answer_with_model(
    run: _Run, question: str, history: Sequence[Message], llm: LLMClient
) -> None:
    run.answer.engine = await llm.model_name()
    session = llm.open(
        system=SYSTEM,
        messages=[*history, Message("user", user_prompt(run.box, question))],
        schema=ANSWER_SCHEMA,
        tools=[t.spec() for t in TOOLS.values()],
    )
    spent = 0
    has_retried = False
    for turn in range(MAX_ROUNDS):
        reply = await _ask(run, session)
        match reply.stop:
            case Stop.TOOLS:
                # Texto suelto antes de consultar: todavía no es la respuesta.
                run.restart()
                spent += len(reply.calls)
                allowed = spent <= MAX_CALLS and turn < MAX_ROUNDS - 2
                session.add_results(await _call(run, reply.calls, allowed=allowed))
            case Stop.REFUSED:
                raise llm_error("refused")
            case Stop.MALFORMED:
                run.restart()
                if has_retried:
                    raise llm_error("incomplete")
                has_retried = True
            case _:
                _finish(run, reply)
                return
    raise llm_error("incomplete")


async def design_chart(box: Toolbox, request: str, llm: LLMClient) -> ChartItem | None:
    """Un gráfico a partir de una frase. El modelo solo dispone de esa herramienta."""
    run = _Run(box, lambda _name, _data: None, Answer())
    session = llm.open(
        system=CHART_SYSTEM,
        messages=[Message("user", user_prompt(box, request))],
        schema=ANSWER_SCHEMA,
        tools=[TOOLS["create_chart"].spec()],
    )
    try:
        async with asyncio.timeout(TIME_LIMIT):
            # Los errores vuelven al modelo, que corrige la definición.
            for _ in range(4):
                reply = await _ask(run, session)
                if reply.stop is Stop.REFUSED:
                    raise llm_error("refused")
                if reply.stop is not Stop.TOOLS:
                    return None
                session.add_results(await _call(run, reply.calls, allowed=True))
                if box.charts:
                    return box.charts[0]
    except TimeoutError as exc:
        raise llm_error("slow") from exc
    return None


async def answer_question(
    box: Toolbox,
    question: str,
    *,
    emit: Emit,
    answer: Answer,
    history: Sequence[Message] = (),
    llm: LLMClient | None = None,
) -> None:
    """Responde y va contando por `emit` lo que pasa. El resultado queda en `answer`."""
    run = _Run(box, emit, answer)
    if llm is None:
        await _answer_locally(run, question)
        return
    try:
        async with asyncio.timeout(TIME_LIMIT):
            await _answer_with_model(run, question, history, llm)
        return
    except TimeoutError:
        failure: LLMError = llm_error("slow")
    except LLMError as exc:
        failure = exc
    log.warning("assistant.model_failed", provider=llm.provider, code=failure.code)
    if answer.statements and failure.code != "refused":
        run.notice(f"{failure.message} La respuesta puede estar incompleta.")
        return
    run.restart()
    run.notice(f"{failure.message} Responde el motor incluido, que es más limitado.")
    await _answer_locally(run, question)
