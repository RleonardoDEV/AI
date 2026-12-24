"""Entorno de Alembic. Admite una conexión ya abierta o DATABASE_URL."""

from __future__ import annotations

import asyncio
from typing import Literal

from alembic import context
from alembic.autogenerate.api import AutogenContext
from sqlalchemy import JSON, Connection

from app.config import get_settings
from app.db import Database
from app.models import Base
from app.models.base import UtcDateTime

config = context.config


def _render_item(kind: str, item: object, autogen: AutogenContext) -> str | Literal[False]:
    # Una migración es historia: no puede depender de tipos que cambien después.
    if kind == "type" and isinstance(item, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    if kind == "type" and isinstance(item, JSON):
        autogen.imports.add("from sqlalchemy.dialects import postgresql")
        return 'sa.JSON().with_variant(postgresql.JSONB(), "postgresql")'
    return False


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        compare_type=True,
        render_item=_render_item,
        # SQLite no sabe alterar columnas: Alembic recrea la tabla.
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_from_settings() -> None:
    database = Database(get_settings().database_url)
    async with database.engine.begin() as connection:
        await connection.run_sync(_run)
    await database.dispose()


existing = config.attributes.get("connection")
if existing is not None:
    _run(existing)
else:
    asyncio.run(_run_from_settings())
