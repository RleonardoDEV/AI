"""Copiloto: preguntas, conversaciones, propuestas y creación asistida."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

import anyio
import structlog
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import Field, StringConstraints
from sqlalchemy import select

from app import formatting as fmt
from app.api.v1.common import ApiModel, CitationOut, Input
from app.api.v1.common import Message as Detail
from app.api.v1.events import sse
from app.api.v1.kpis import KpiIn
from app.api.v1.planning import BaselineIn, ReplanApplyIn, add_baseline, replan_project
from app.api.v1.reports import add_report
from app.assistant.answer import NO_ANSWER, Statement
from app.assistant.apply import apply_change
from app.assistant.engine import Answer, Step, answer_question, design_chart
from app.assistant.kpi_design import KpiDraft, draft_kpi, kpi_with_model
from app.assistant.kpi_words import NotUnderstoodError
from app.assistant.plans import (
    PlanDraft,
    PlanRisk,
    dates_in,
    outline_from_template,
    outline_with_model,
    schedule_outline,
)
from app.assistant.proposals import (
    CreateReport,
    CreateRoutine,
    Proposal,
    Replan,
    TakeBaseline,
)
from app.assistant.toolbox import AskedChart, ChartItem, Toolbox
from app.auth.deps import CurrentUser, Principal, Writer
from app.authz.projects import choose_projects, list_projects, require_project
from app.charts.result import ChartData
from app.charts.spec import ChartSpec
from app.charts.suggest import suggest_chart, unread
from app.context import AppContext, Ctx, Db
from app.errors import ConflictError, InvalidError, NotFoundError
from app.intelligence.grading import plural
from app.intelligence.kpi.formula import FormulaError
from app.llm.base import LLMError, Message
from app.models import ChatMessage, Conversation
from app.services import audit
from app.services.conversations import (
    HISTORY_MESSAGES,
    add_message,
    as_history,
    load_messages,
    require_conversation,
    title_from,
)
from app.services.kpis import workspace_kpis
from app.services.mutations import commit_change, editable_project
from app.services.routines import create_routine
from app.services.workspace import WorkspaceSettings

log = structlog.get_logger(__name__)
router = APIRouter(tags=["copiloto"])

_PING_SECONDS = 15.0
_FAILED = "No se ha podido completar la respuesta. Inténtalo otra vez."
Question = Annotated[str, StringConstraints(min_length=1, max_length=2000)]


# ── Modelos ─────────────────────────────────────────────────────────────────
class ChartItemOut(ApiModel):
    id: str
    spec: ChartSpec
    data: ChartData
    project_ids: list[uuid.UUID]

    @classmethod
    def of(cls, item: ChartItem) -> ChartItemOut:
        return cls(id=item.id, spec=item.spec, data=item.data, project_ids=list(item.project_ids))


class StepOut(ApiModel):
    id: str
    label: str
    status: Literal["running", "done", "error"]


class AnswerOut(ApiModel):
    # «local» o el nombre del modelo que ha respondido.
    engine: str
    statements: list[Statement] = Field(default_factory=list)
    evidence: list[CitationOut] = Field(default_factory=list)
    charts: list[ChartItemOut] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)
    steps: list[StepOut] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)
    note: str | None = None
    notice: str | None = None
    discarded: int = 0


class MessageOut(ApiModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    text: str
    created_at: dt.datetime
    answer: AnswerOut | None = None

    @classmethod
    def of(cls, item: ChatMessage) -> MessageOut:
        is_answer = item.role == "assistant"
        return cls(
            id=item.id,
            role="assistant" if is_answer else "user",
            text=item.text,
            created_at=item.created_at,
            answer=AnswerOut.model_validate(item.payload) if is_answer else None,
        )


class ConversationOut(ApiModel):
    id: uuid.UUID
    title: str
    project_id: uuid.UUID | None
    updated_at: dt.datetime


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut]


class ConversationPatch(Input):
    title: Annotated[str, StringConstraints(min_length=1, max_length=160)]


class AskedChartIn(Input):
    """El gráfico por el que se pregunta, tal como se está viendo."""

    spec: ChartSpec
    # Vacío = todos los que ve quien pregunta.
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class AskIn(Input):
    question: Question
    conversation_id: uuid.UUID | None = None
    # Proyecto abierto al preguntar: «¿cómo va?» se refiere a él.
    project_id: uuid.UUID | None = None
    chart: AskedChartIn | None = None


class AssistantStatusOut(ApiModel):
    provider: str
    # None con el motor incluido, o si el proveedor no responde.
    model: str | None
    is_ai: bool
    problem: str | None
    suggestions: list[str]


# ── Piezas ──────────────────────────────────────────────────────────────────
def _citations(box: Toolbox, statements: list[Statement]) -> list[CitationOut]:
    ids = dict.fromkeys(i for s in statements for i in s.evidence_ids)
    return [CitationOut.of(e) for e in box.ledger.subset(ids)]


def _answer_out(box: Toolbox, answer: Answer) -> AnswerOut:
    return AnswerOut(
        engine=answer.engine,
        statements=answer.statements,
        evidence=_citations(box, answer.statements),
        charts=[ChartItemOut.of(c) for c in box.charts],
        proposals=box.proposals,
        steps=[StepOut.model_validate(s) for s in answer.steps],
        follow_ups=answer.follow_ups,
        note=answer.note,
        notice=answer.notice,
        discarded=answer.discarded,
    )


async def _toolbox(
    context: AppContext,
    db: Db,
    principal: Principal,
    project_id: uuid.UUID | None,
    chart: AskedChartIn | None = None,
) -> Toolbox:
    focus = await require_project(db, principal, project_id) if project_id else None
    projects = await list_projects(db, principal)
    asked = None
    if chart is not None:
        of = await choose_projects(db, principal, chart.project_ids) if chart.project_ids else ()
        asked = AskedChart(chart.spec, tuple(of))
    return Toolbox(context, principal, projects, focus=focus, asked=asked)


def _plain(statements: list[Statement], answer: Answer) -> str:
    """La respuesta como texto: lo que se busca, se copia y lee el modelo después."""
    return "\n".join(s.text for s in statements) or answer.note or NO_ANSWER


def _event_data(box: Toolbox, data: Any) -> Any:
    match data:
        case Statement():
            return {
                "statement": data.model_dump(mode="json"),
                "evidence": [c.model_dump(mode="json") for c in _citations(box, [data])],
            }
        case ChartItem():
            return ChartItemOut.of(data).model_dump(mode="json")
        case Proposal():
            return data.model_dump(mode="json")
        case Step():
            return StepOut.model_validate(data).model_dump(mode="json")
        case str():
            return {"text": data}
        case _:
            return data


class _Reply:
    """Una respuesta en marcha: la calcula una tarea y la va leyendo la conexión."""

    def __init__(
        self,
        context: AppContext,
        box: Toolbox,
        question: str,
        conversation: Conversation,
        history: list[Message],
    ) -> None:
        self._context = context
        self._box = box
        self._question = question
        self._conversation = conversation
        self._history = history
        self._message_id = uuid.uuid4()
        self._answer = Answer()
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()

    def _emit(self, name: str, data: Any) -> None:
        self._queue.put_nowait(sse(name, _event_data(self._box, data)))

    async def _save(self) -> MessageOut:
        out = _answer_out(self._box, self._answer)
        async with self._context.db.sessions() as db:
            conversation = await db.merge(self._conversation)
            message = await add_message(
                db,
                conversation,
                "assistant",
                _plain(self._answer.statements, self._answer),
                message_id=self._message_id,
                payload=out.model_dump(mode="json"),
            )
            audit.record(
                db,
                tenant_id=conversation.tenant_id,
                user_id=conversation.user_id,
                action="assistant.asked",
                project_id=conversation.project_id,
                engine=self._answer.engine,
                statements=len(self._answer.statements),
                discarded=self._answer.discarded,
            )
            await db.commit()
        return MessageOut.of(message)

    async def _work(self) -> None:
        try:
            await answer_question(
                self._box,
                self._question,
                emit=self._emit,
                answer=self._answer,
                history=self._history,
                llm=self._context.llm,
            )
            saved = await self._save()
            self._queue.put_nowait(sse("done", saved.model_dump(mode="json")))
        except asyncio.CancelledError:
            # Quien preguntaba se ha ido: se guarda lo que ya había leído.
            if self._answer.statements:
                self._answer.notice = "La respuesta se interrumpió."
                with anyio.CancelScope(shield=True):
                    await self._save()
            raise
        except Exception:
            log.exception("assistant.failed")
            self._queue.put_nowait(
                sse(
                    "error", {"text": "No se ha podido completar la respuesta. Inténtalo otra vez."}
                )
            )
        finally:
            self._queue.put_nowait(None)

    async def stream(self, question_id: uuid.UUID) -> AsyncIterator[str]:
        yield sse(
            "start",
            {
                "conversation_id": self._conversation.id,
                "title": self._conversation.title,
                "question_id": question_id,
                "message_id": self._message_id,
            },
        )
        worker = asyncio.create_task(self._work())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(self._queue.get(), _PING_SECONDS)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    return
                yield item
        finally:
            worker.cancel()
            with anyio.CancelScope(shield=True):
                await asyncio.wait({worker}, timeout=10)


# ── Preguntas ───────────────────────────────────────────────────────────────
_PORTFOLIO_QUESTIONS = (
    "¿Cómo van los proyectos?",
    "¿Qué es lo más urgente?",
    "¿Qué ha cambiado esta semana?",
    "Gráfico de la probabilidad de retraso por proyecto",
)
_PROJECT_QUESTIONS = (
    "¿Cómo va el proyecto?",
    "¿Cuándo terminará?",
    "¿Qué tareas están bloqueadas?",
    "¿Qué pasa si añadimos una persona?",
)


@router.get("/assistant/status")
async def assistant_status(
    _principal: CurrentUser, context: Ctx, project_id: uuid.UUID | None = None
) -> AssistantStatusOut:
    """Quién responde y por dónde empezar."""
    model = problem = None
    if context.llm is not None:
        try:
            model = await context.llm.model_name()
        except LLMError as exc:
            problem = exc.message
    return AssistantStatusOut(
        provider=context.llm.provider if context.llm else "local",
        model=model,
        is_ai=context.llm is not None and problem is None,
        problem=problem,
        suggestions=list(_PROJECT_QUESTIONS if project_id else _PORTFOLIO_QUESTIONS),
    )


@router.post("/assistant/ask", response_class=StreamingResponse)
async def ask(body: AskIn, principal: CurrentUser, context: Ctx, db: Db) -> StreamingResponse:
    """Responde por partes (Server-Sent Events).

    Eventos: `start`, `step`, `statement`, `chart`, `proposal`, `note`, `notice`,
    `reset`, `follow_ups` y, al final, `done` con el mensaje guardado o `error`.
    """
    context.count_ai_call(principal.user.id)
    box = await _toolbox(context, db, principal, body.project_id, body.chart)
    history: list[Message] = []
    if body.conversation_id is not None:
        conversation = await require_conversation(db, principal, body.conversation_id)
        history = as_history(await load_messages(db, conversation.id, limit=HISTORY_MESSAGES))
    else:
        conversation = Conversation(
            tenant_id=principal.tenant.id,
            user_id=principal.user.id,
            project_id=body.project_id,
            title=title_from(body.question),
        )
        db.add(conversation)
        await db.flush()
    asked = await add_message(db, conversation, "user", body.question)
    await db.commit()
    # La respuesta puede tardar: no se retiene la conexión mientras tanto.
    await db.close()
    reply = _Reply(context, box, body.question, conversation, history)
    return StreamingResponse(
        reply.stream(asked.id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


# ── Conversaciones ──────────────────────────────────────────────────────────
@router.get("/assistant/conversations")
async def list_conversations(principal: CurrentUser, db: Db) -> list[ConversationOut]:
    rows = await db.scalars(
        select(Conversation)
        .where(
            Conversation.tenant_id == principal.tenant.id,
            Conversation.user_id == principal.user.id,
        )
        .order_by(Conversation.updated_at.desc())
        .limit(100)
    )
    return [ConversationOut.model_validate(c) for c in rows]


@router.get("/assistant/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: uuid.UUID, principal: CurrentUser, db: Db
) -> ConversationDetailOut:
    conversation = await require_conversation(db, principal, conversation_id)
    messages = await load_messages(db, conversation.id)
    return ConversationDetailOut(
        **ConversationOut.model_validate(conversation).model_dump(),
        messages=[MessageOut.of(m) for m in messages],
    )


@router.patch("/assistant/conversations/{conversation_id}")
async def rename_conversation(
    conversation_id: uuid.UUID, body: ConversationPatch, principal: CurrentUser, db: Db
) -> ConversationOut:
    conversation = await require_conversation(db, principal, conversation_id)
    conversation.title = body.title
    await db.commit()
    return ConversationOut.model_validate(conversation)


@router.delete("/assistant/conversations/{conversation_id}")
async def delete_conversation(conversation_id: uuid.UUID, principal: CurrentUser, db: Db) -> Detail:
    conversation = await require_conversation(db, principal, conversation_id)
    await db.delete(conversation)
    await db.commit()
    return Detail(detail="Conversación borrada.")


# ── Propuestas ──────────────────────────────────────────────────────────────
async def _apply(proposal: Proposal, principal: Principal, context: AppContext, db: Db) -> str:
    """Con los permisos de quien confirma, que pueden no ser los de quien preguntó."""
    project_id, item = proposal.project_id, proposal.item
    if isinstance(item, CreateReport):
        return str((await add_report(item.body, principal, context, db)).id)
    if isinstance(item, CreateRoutine):
        return str((await create_routine(context, db, principal, item.body)).id)
    if project_id is None:
        raise ConflictError("La propuesta no dice de qué proyecto es.")
    if isinstance(item, TakeBaseline):
        baseline = BaselineIn(name=item.name, is_reference=item.is_reference)
        return (await add_baseline(project_id, baseline, principal, context, db)).name
    if isinstance(item, Replan):
        plan = ReplanApplyIn(
            revision=item.revision, as_of=item.as_of, pull_forward=item.pull_forward
        )
        moved = (await replan_project(project_id, plan, principal, context, db)).moved
        return plural(moved, "tarea movida", "tareas movidas")
    project = await editable_project(db, principal, project_id)
    done = await apply_change(db, principal, project, item, context.today())
    await commit_change(context, db, principal, project, done.action, key=done.key)
    return done.key


@router.post(
    "/assistant/conversations/{conversation_id}/messages/{message_id}/proposals/{proposal_id}/apply"
)
async def apply_proposal(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    proposal_id: str,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> Proposal:
    """Aplica un cambio que propuso el copiloto. Solo lo hace la persona, y una vez."""
    async with context.apply_lock:
        conversation = await require_conversation(db, principal, conversation_id)
        message = await db.scalar(
            select(ChatMessage)
            .where(ChatMessage.id == message_id, ChatMessage.conversation_id == conversation.id)
            .with_for_update()
        )
        if message is None or message.role != "assistant":
            raise NotFoundError("El mensaje no existe.")
        answer = AnswerOut.model_validate(message.payload)
        proposal = next((p for p in answer.proposals if p.id == proposal_id), None)
        if proposal is None:
            raise NotFoundError("La propuesta no existe.")
        if proposal.status == "applied":
            raise ConflictError("Esta propuesta ya se aplicó.")
        # Se marca en la misma transacción que el cambio: o las dos cosas o ninguna.
        proposal.status = "applied"
        message.payload = answer.model_dump(mode="json")
        proposal.result = await _apply(proposal, principal, context, db)
        message.payload = answer.model_dump(mode="json")
        await db.commit()
    return proposal


# ── Creación asistida ───────────────────────────────────────────────────────
class DesignIn(Input):
    text: Question
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class ChartDesignOut(ApiModel):
    spec: ChartSpec
    engine: str
    notice: str | None = None


class KpiDesignOut(ApiModel):
    kpi: KpiIn
    engine: str
    notice: str | None = None


class PlanIn(Input):
    text: Annotated[str, StringConstraints(min_length=3, max_length=6000)]
    start_date: dt.date | None = None
    target_end: dt.date | None = None


class PlanTaskOut(ApiModel):
    key: str
    title: str
    phase: str | None
    role: str | None
    planned_start: dt.date
    planned_end: dt.date
    estimated_hours: float | None
    milestone: bool
    depends_on: list[str]


class PlanDraftOut(ApiModel):
    name: str
    category: str | None
    description: str | None
    start_date: dt.date
    target_end: dt.date
    tasks: list[PlanTaskOut]
    risks: list[PlanRisk]
    notes: list[str]
    engine: str
    notice: str | None = None

    @classmethod
    def of(cls, draft: PlanDraft, engine: str, notice: str | None) -> PlanDraftOut:
        return cls(
            name=draft.outline.name,
            category=draft.outline.category or None,
            description=draft.outline.description or None,
            start_date=draft.start,
            target_end=draft.target_end,
            tasks=[
                PlanTaskOut(
                    key=d.task.key,
                    title=d.task.title,
                    phase=d.task.phase or None,
                    role=d.task.role or None,
                    planned_start=d.start,
                    planned_end=d.end,
                    estimated_hours=d.task.hours or None,
                    milestone=d.task.milestone,
                    depends_on=d.task.after,
                )
                for d in draft.tasks
            ],
            risks=draft.outline.risks,
            notes=list(draft.notes),
            engine=engine,
            notice=notice,
        )


def _fallback_notice(exc: LLMError) -> str:
    return f"{exc.message} Se ha usado el motor incluido."


@router.post("/ai/chart")
async def suggest_chart_spec(
    body: DesignIn, principal: CurrentUser, context: Ctx, db: Db
) -> ChartDesignOut:
    """«Horas pendientes por persona» → un gráfico listo para editar."""
    context.count_ai_call(principal.user.id)
    focus = body.project_ids[0] if len(body.project_ids) == 1 else None
    box = await _toolbox(context, db, principal, focus)
    notice = None
    if context.llm is not None:
        try:
            item = await design_chart(box, body.text, context.llm)
            if item is not None:
                return ChartDesignOut(spec=item.spec, engine=await context.llm.model_name())
        except LLMError as exc:
            notice = _fallback_notice(exc)
    scoped = await box.load([box.focus] if box.focus else box.projects)
    people = [r.resource for s in scoped for r in s.analysis.data.resources]
    kpis = await workspace_kpis(db, principal.tenant.id)
    spec = suggest_chart(body.text, kpis, people)
    if spec is None:
        raise InvalidError(
            "No he reconocido qué quieres representar. Prueba con algo como «tareas por "
            "responsable» o «evolución del avance por proyecto»."
        )
    if missed := unread(body.text, spec, kpis):
        words = fmt.join([f"«{word[:40]}»" for word in missed[:5]])
        ignored = f"No he sabido usar {words}: revisa si el gráfico es lo que querías."
        notice = f"{notice} {ignored}" if notice else ignored
    return ChartDesignOut(spec=spec, engine="local", notice=notice)


@router.post("/ai/kpi")
async def suggest_kpi(body: DesignIn, principal: Writer, context: Ctx) -> KpiDesignOut:
    """«Porcentaje de tareas bloqueadas» → una fórmula lista para revisar."""
    context.count_ai_call(principal.user.id)
    engine, notice = "local", None
    draft: KpiDraft | None = None
    if context.llm is not None:
        try:
            draft = await kpi_with_model(context.llm, body.text)
            engine = await context.llm.model_name()
        except FormulaError as exc:
            raise InvalidError(str(exc)) from exc
        except LLMError as exc:
            notice = _fallback_notice(exc)
    try:
        draft = draft or draft_kpi(body.text)
    except NotUnderstoodError as exc:
        raise InvalidError(
            f"{exc} Prueba con algo como «porcentaje de tareas bloqueadas» o «coste por hora "
            "trabajada»."
        ) from exc
    return KpiDesignOut(kpi=KpiIn.model_validate(draft.model_dump()), engine=engine, notice=notice)


@router.post("/ai/plan")
async def draft_plan(body: PlanIn, principal: Writer, context: Ctx) -> PlanDraftOut:
    """Descripción de un proyecto → plan con fases, tareas, hitos y riesgos."""
    context.count_ai_call(principal.user.id)
    start, target = dates_in(body.text, context.today())
    start = body.start_date or start or context.today()
    target = body.target_end or target
    if target is not None and target <= start:
        raise InvalidError("La fecha de fin tiene que ser posterior al inicio.")
    engine, notice, outline = "local", None, None
    if context.llm is not None:
        try:
            outline = await outline_with_model(context.llm, body.text)
            engine = await context.llm.model_name()
        except LLMError as exc:
            notice = _fallback_notice(exc)
    draft = schedule_outline(
        outline or outline_from_template(body.text),
        start=start,
        target_end=target,
        calendar=WorkspaceSettings.of(principal.tenant).calendar(),
    )
    return PlanDraftOut.of(draft, engine, notice)
