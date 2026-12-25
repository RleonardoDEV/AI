"""Estado de la aplicación y dependencias de FastAPI."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.entra import EntraClient
from app.auth.ratelimit import RateLimiter
from app.config import Settings
from app.db import Database
from app.llm.base import LLMClient
from app.services.cache import ComputeCache
from app.services.events import EventBus


@dataclass
class AppContext:
    settings: Settings
    db: Database
    events: EventBus = field(default_factory=EventBus)
    cache: ComputeCache = field(default_factory=ComputeCache)
    login_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(10, 15 * 60))
    ai_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(60, 60 * 60))
    routine_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(30, 60 * 60))
    mcp_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(600, 60 * 60))
    share_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(10, 15 * 60))
    # Ir a Microsoft no prueba ninguna contraseña: una oficina entera comparte dirección.
    entra_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(200, 15 * 60))
    # None = cuentas propias.
    entra: EntraClient | None = None
    # None = sin proveedor de IA: responde el motor incluido.
    llm: LLMClient | None = None
    # Confirmar dos veces la misma propuesta no puede aplicarla dos veces.
    apply_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Exigido para crear la primera cuenta fuera de local: sin él, cualquiera que
    # llegue antes que el dueño a un servidor recién publicado se lo quedaría.
    setup_code: str | None = None
    # Fecha fija para tests. En ejecución normal, siempre la real.
    fixed_today: dt.date | None = None

    def count_ai_call(self, user_id: uuid.UUID) -> None:
        """Cada petición a un proveedor cuesta dinero: se limita por persona."""
        if self.llm is not None:
            self.ai_limiter.check(f"ai:{user_id}")

    def today(self) -> dt.date:
        if self.fixed_today is not None:
            return self.fixed_today
        return dt.datetime.now(ZoneInfo(self.settings.timezone)).date()


def get_context(request: Request) -> AppContext:
    context: AppContext = request.app.state.context
    return context


Ctx = Annotated[AppContext, Depends(get_context)]


async def get_db(context: Ctx) -> AsyncIterator[AsyncSession]:
    async with context.db.sessions() as session:
        yield session


Db = Annotated[AsyncSession, Depends(get_db)]
