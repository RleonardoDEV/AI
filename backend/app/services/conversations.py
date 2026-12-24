"""Conversaciones con el copiloto: privadas de quien pregunta."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.errors import NotFoundError
from app.llm.base import Message
from app.models import ChatMessage, Conversation, utcnow

# Turnos anteriores que lee el modelo para entender «¿y el otro?».
HISTORY_MESSAGES = 12
_HISTORY_CHARS = 2000


def title_from(question: str) -> str:
    text = re.sub(r"\s+", " ", question).strip()
    return f"{text[:77]}…" if len(text) > 78 else text


async def require_conversation(
    db: AsyncSession, principal: Principal, conversation_id: uuid.UUID
) -> Conversation:
    """La de otra persona no existe, ni siquiera para quien administra el espacio."""
    found = await db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == principal.tenant.id,
            Conversation.user_id == principal.user.id,
        )
    )
    if found is None:
        raise NotFoundError("La conversación no existe.")
    return found


async def load_messages(
    db: AsyncSession, conversation_id: uuid.UUID, *, limit: int | None = None
) -> list[ChatMessage]:
    """En orden. Con límite, los más recientes."""
    query = (
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id)
    )
    rows = (await db.scalars(query.limit(limit) if limit else query)).all()
    return list(reversed(rows))


def as_history(messages: Sequence[ChatMessage]) -> list[Message]:
    """Turnos anteriores como texto plano, siempre alternos y empezando por la persona.

    Las evidencias de otra respuesta no se reenvían: sus identificadores ya no
    valen, y así el modelo vuelve a consultar en vez de citar datos viejos.
    """
    history: list[Message] = []
    for item in messages:
        text = item.text.strip()[:_HISTORY_CHARS]
        role: Any = "user" if item.role == "user" else "assistant"
        if not text or (not history and role != "user"):
            continue
        if history and history[-1].role == role:
            history[-1] = Message(role, text)
        else:
            history.append(Message(role, text))
    if history and history[-1].role == "user":
        # Pregunta que se quedó sin respuesta.
        history.pop()
    return history


async def add_message(
    db: AsyncSession,
    conversation: Conversation,
    role: str,
    text: str,
    *,
    message_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> ChatMessage:
    message = ChatMessage(
        id=message_id or uuid.uuid4(),
        tenant_id=conversation.tenant_id,
        conversation_id=conversation.id,
        role=role,
        text=text,
        payload=payload or {},
        created_at=utcnow(),
    )
    db.add(message)
    conversation.updated_at = utcnow()
    return message
