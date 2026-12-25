"""Lee el acta de una reunión y lleva al proyecto lo que una persona ha aceptado."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

import anyio.to_thread
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.minutes import (
    MAX_CHARS,
    Board,
    MinutesItem,
    Passage,
    minutes_with_model,
    resolve,
)
from app.assistant.minutes_rules import meeting_day, read_minutes
from app.auth.deps import Principal
from app.context import AppContext
from app.errors import InvalidError
from app.ingestion.documents.extract import read_document
from app.intelligence.grading import plural
from app.llm.base import LLMError
from app.models import Document, DocumentChunk, Project
from app.services.projects import load_project_data
from app.services.workspace import WorkspaceSettings


@dataclass(frozen=True, slots=True)
class Meeting:
    """Lo que dice un acta, listo para revisar."""

    items: list[MinutesItem]
    board: Board
    engine: str
    notes: tuple[str, ...]


async def passages_of(db: AsyncSession, document: Document) -> list[Passage]:
    rows = await db.scalars(
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document.id)
        .order_by(DocumentChunk.ordinal)
    )
    return [Passage(c.locator, c.text, c.injection_flag) for c in rows]


async def passages_in(text: str) -> list[Passage]:
    chunks = await anyio.to_thread.run_sync(read_document, "acta.md", text.encode())
    return [Passage(c.locator, c.text, c.is_suspicious) for c in chunks]


def _within_limit(passages: Sequence[Passage]) -> list[Passage]:
    kept, size = [], 0
    for passage in passages:
        size += len(passage.text)
        if size > MAX_CHARS:
            break
        kept.append(passage)
    return kept


async def _board(
    context: AppContext, db: AsyncSession, principal: Principal, project: Project, held_on: dt.date
) -> Board:
    data = (await load_project_data(db, [project], context.today()))[project.id]
    return Board(
        data=data,
        held_on=held_on,
        calendar=WorkspaceSettings.of(principal.tenant).calendar(),
        client=project.client,
        manager=project.manager,
    )


async def read_meeting(
    context: AppContext,
    db: AsyncSession,
    principal: Principal,
    project: Project,
    passages: Sequence[Passage],
    held_on: dt.date | None,
) -> Meeting:
    today = context.today()
    held_on = held_on or meeting_day(passages, today) or today
    if held_on > today:
        raise InvalidError("La reunión no puede ser posterior a hoy.")
    board = await _board(context, db, principal, project, held_on)
    engine, notes = "local", []
    read = _within_limit(passages)
    if len(read) < len(passages):
        notes.append("El acta es muy larga: solo se ha leído el principio.")
    passages = read
    # Un fragmento que se dirige a una IA no llega al modelo; las reglas no obedecen a nadie.
    suspicious = [p for p in passages if p.is_suspicious]
    if context.llm is not None and len(suspicious) < len(passages):
        try:
            clean = [p for p in passages if not p.is_suspicious]
            points, dropped = await minutes_with_model(context.llm, clean, board)
            engine = await context.llm.model_name()
            points += read_minutes(suspicious, board)
            if dropped:
                lost = plural(dropped, "punto", "puntos")
                notes.append(f"Se ha descartado {lost} cuya cita no aparece en el acta.")
        except LLMError as exc:
            notes.append(f"{exc.message} Se ha usado el motor incluido.")
    if engine == "local":
        points = await anyio.to_thread.run_sync(read_minutes, passages, board)
    if suspicious:
        notes.append(
            "Hay fragmentos con texto oculto o que parece dirigirse a una IA. Lo que sale de "
            "ellos no viene marcado."
        )
    return Meeting(resolve(points, board), board, engine, tuple(notes))
