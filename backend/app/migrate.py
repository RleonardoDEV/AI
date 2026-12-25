"""Aplica las migraciones al arrancar.

Alembic no tiene API asíncrona: se ejecuta en un hilo sobre la conexión abierta.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, text

from app.db import Database

_SCRIPTS = Path(__file__).parent / "migrations"
# Un número cualquiera, siempre el mismo: identifica este candado en PostgreSQL.
_LOCK = 4_270_001


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(_SCRIPTS))
    return config


def _upgrade(connection: Connection) -> None:
    if connection.dialect.name == "postgresql":
        # En un despliegue conviven un momento la versión que sale y la que entra: la segunda
        # que llegue espera, y encuentra el trabajo hecho.
        connection.execute(text(f"SELECT pg_advisory_xact_lock({_LOCK})"))
    config = alembic_config()
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


async def upgrade_database(database: Database) -> None:
    async with database.engine.begin() as connection:
        await connection.run_sync(_upgrade)
