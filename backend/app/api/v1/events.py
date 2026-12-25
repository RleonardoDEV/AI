"""Canal en vivo (Server-Sent Events)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.auth.deps import CurrentUser, Principal
from app.authz.projects import visible_projects
from app.context import AppContext, Ctx, Db
from app.models import Project

router = APIRouter(tags=["eventos"])

_KEEPALIVE_SECONDS = 20.0


def sse(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


async def _can_see(context: AppContext, principal: Principal, project_id: uuid.UUID) -> bool:
    """Se consulta en cada evento: un permiso retirado deja de avisar en el acto."""
    if principal.is_admin:
        return True
    async with context.db.sessions() as db:
        query = visible_projects(principal).where(Project.id == project_id)
        return await db.scalar(query) is not None


async def _stream(
    request: Request, context: AppContext, principal: Principal
) -> AsyncIterator[str]:
    with context.events.subscribe(principal.tenant.id) as queue:
        yield sse("ready", {})
        while not await request.is_disconnected():
            try:
                event = await asyncio.wait_for(queue.get(), _KEEPALIVE_SECONDS)
            except TimeoutError:
                # Mantiene viva la conexión a través de proxies intermedios.
                yield ": ping\n\n"
                continue
            if event is None:
                return
            if event.user_id not in (None, principal.user.id):
                continue
            if event.project_id and not await _can_see(context, principal, event.project_id):
                continue
            yield sse(event.kind, {"project_id": event.project_id})


@router.get("/events", response_class=StreamingResponse)
async def stream_events(
    request: Request, principal: CurrentUser, context: Ctx, db: Db
) -> StreamingResponse:
    # El canal dura horas: sin esto, cada pestaña abierta retendría una conexión.
    await db.close()
    return StreamingResponse(
        _stream(request, context, principal),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
