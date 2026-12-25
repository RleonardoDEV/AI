"""Ficheros Excel de prueba, deliberadamente sucios.

Los planes de proyecto reales no son tablas limpias: la cabecera no está en la
fila 1, hay fechas como texto, filas de subtotal y estados que nadie normalizó.
Estas fixtures reproducen ese desorden a propósito (docs/00, P4).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import os
import shutil
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from argon2 import PasswordHasher

from app.auth import passwords
from app.config import Settings
from app.context import AppContext
from app.db import Database
from app.main import create_app
from app.models import Base
from tests.api import Api
from tests.factories import TODAY


@pytest.fixture(autouse=True, scope="session")
def _cheap_passwords() -> None:
    """El coste de Argon2 es deliberado en producción y puro lastre en los tests."""
    passwords._hasher = PasswordHasher(time_cost=1, memory_cost=64, parallelism=1)


# SQLite por defecto. Con esta variable, las mismas pruebas sobre PostgreSQL.
SERVER = os.environ.get("TEST_DATABASE_URL") or None


def _open(name: Path | str) -> Database:
    if SERVER is None:
        return Database(f"sqlite+aiosqlite:///{name}")
    return Database(make_url(SERVER).set(database=str(name)).render_as_string(hide_password=False))


async def _on_server(command: str) -> None:
    """Crear y borrar bases de datos no se puede dentro de una transacción."""
    assert SERVER is not None
    engine = create_async_engine(SERVER, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.execute(text(command))
    await engine.dispose()


async def _copy(template: Path | str, folder: Path) -> Path | str:
    """Copia de una base ya preparada: crear el esquema en cada prueba tarda cien veces más."""
    if SERVER is None:
        return Path(shutil.copy(template, folder / f"{uuid.uuid4().hex[:12]}.db"))
    name = f"prueba_{uuid.uuid4().hex[:12]}"
    await _on_server(f"CREATE DATABASE {name} TEMPLATE {template} STRATEGY FILE_COPY")
    return name


async def _drop(name: Path | str) -> None:
    """Sin FORCE: exigiría permiso para echar al autovacuum, y sin él PostgreSQL ya lo espera.

    Así, además, una conexión que alguien se deje abierta se nota aquí.
    """
    if SERVER is not None:
        await _on_server(f"DROP DATABASE IF EXISTS {name}")


def _context(db: Database) -> AppContext:
    settings = Settings(_env_file=None, app_env="local", log_level="ERROR")
    return AppContext(settings=settings, db=db, fixed_today=TODAY)


def _client(context: AppContext) -> Api:
    return Api(httpx.ASGITransport(app=create_app(context, background=False)), context)


@pytest.fixture(scope="session")
def blank_file(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path | str]:
    """Base de datos con el esquema y sin nada más."""
    name: Path | str = tmp_path_factory.mktemp("plantilla") / "vacia.db"
    if SERVER is not None:
        name = f"plantilla_{uuid.uuid4().hex[:12]}"

    async def create() -> None:
        if SERVER is not None:
            await _on_server(f"CREATE DATABASE {name}")
        db = _open(name)
        async with db.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await db.dispose()

    asyncio.run(create())
    yield name
    asyncio.run(_drop(name))


@pytest.fixture(scope="session")
def demo_file(
    tmp_path_factory: pytest.TempPathFactory, blank_file: Path | str, _cheap_passwords: None
) -> Iterator[tuple[Path | str, dict[str, Any]]]:
    """Una visita a la demostración, con su sesión, para los tests que solo la consultan."""

    async def visit() -> tuple[Path | str, dict[str, Any]]:
        name = await _copy(blank_file, tmp_path_factory.mktemp("demo"))
        db = _open(name)
        api = _client(_context(db))
        session: dict[str, Any] = await api.post("/auth/demo", {"client": "native"}, expect=201)
        await api.http.aclose()
        await db.dispose()
        return name, session

    name, session = asyncio.run(visit())
    yield name, session
    asyncio.run(_drop(name))


@pytest.fixture
async def database(tmp_path: Path, blank_file: Path | str) -> AsyncIterator[Database]:
    name = await _copy(blank_file, tmp_path)
    db = _open(name)
    yield db
    await db.dispose()
    await _drop(name)


@pytest.fixture
def context(database: Database) -> AppContext:
    return _context(database)


@pytest.fixture
async def anon(context: AppContext) -> AsyncIterator[Api]:
    """Alguien sin sesión, contra una instalación recién creada."""
    api = _client(context)
    yield api
    await api.http.aclose()


@pytest.fixture
async def demo(
    tmp_path: Path, demo_file: tuple[Path | str, dict[str, Any]]
) -> AsyncIterator[Api]:
    """Quien entra a la demostración, en una instalación sin nada más."""
    template, session = demo_file
    name = await _copy(template, tmp_path)
    db = _open(name)
    api = _client(_context(db))
    yield api.use(session)
    await api.http.aclose()
    await db.dispose()
    await _drop(name)


@pytest.fixture
async def admin(anon: Api) -> Api:
    return await anon.anonymous().setup()


def _to_bytes(workbook: Workbook) -> bytes:
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def messy_project_plan() -> bytes:
    """Plan de proyecto con cabecera en la fila 7 y varias filas problemáticas."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Tareas"  # nombre en español: debe resolverse por alias

    # Filas 1-6: logo, título, metadatos. Ruido antes de la cabecera.
    ws["A1"] = "CONSULTORÍA ACME"
    ws["A2"] = "Project Plan - Project X"
    ws["A4"] = "Cliente:"
    ws["B4"] = "Client A"
    ws["A5"] = "Última actualización:"
    ws["B5"] = dt.datetime(2026, 8, 21)

    header = [
        "Task ID", "Tarea", "Owner", "Planned Start", "Fin Planificado",
        "Actual End", "Estado", "Estimated Hours", "Horas Reales",
        "Hito", "Depends On", "Critica", "Comentarios",
    ]
    ws.append([])  # fila 6 vacía
    for column, value in enumerate(header, start=1):
        ws.cell(row=7, column=column, value=value)

    rows = [
        # ok, retrasada y crítica
        ["T-001", "Análisis funcional", "Ana", dt.datetime(2026, 6, 1), dt.datetime(2026, 6, 20),
         dt.datetime(2026, 6, 28), "Completada", 80, 96, "No", "", "Sí", "cerrada tarde"],
        # fecha como texto en formato europeo
        ["T-002", "Diseño técnico", "Beto", "01/07/2026", "25/07/2026",
         None, "En curso", 120, 140, "no", "T-001", "sí", ""],
        # bloqueada
        ["T-003", "Integración con ERP", "Carla", dt.datetime(2026, 7, 1), dt.datetime(2026, 8, 10),
         None, "Blocked", 160, 60, "NO", "T-002", "SI", "espera al cliente"],
        # otra bloqueada, crítica y retrasada
        ["T-004", "Pruebas de integración", "Dani", dt.datetime(2026, 8, 1),
         dt.datetime(2026, 8, 18),
         None, "on hold", 80, 20, "No", "T-003", "Sí", ""],
        # hito abierto y retrasado
        ["T-005", "UAT start", "Ana", dt.datetime(2026, 8, 15), dt.datetime(2026, 8, 18),
         None, "Pendiente", 0, 0, "Sí", "T-004", "Sí", "hito contractual"],
        # ESTADO DESCONOCIDO -> cuarentena, no se convierte a NOT_STARTED
        ["T-006", "Formación", "Beto", dt.datetime(2026, 9, 1), dt.datetime(2026, 9, 5),
         None, "Semi-hecho", 16, 0, "No", "", "No", ""],
        # FECHA IMPOSIBLE DE PARSEAR -> cuarentena
        ["T-007", "Documentación", "Carla", None, "cuando se pueda",
         None, "Pendiente", 24, 0, "No", "", "No", ""],
        # FILA DE SUBTOTAL -> cuarentena con su propio motivo
        [None, None, None, None, None, None, None, 480, 316, None, None, None, "TOTAL"],
        # fila completamente vacía -> se ignora, no cuenta como error
        [None, None, None, None, None, None, None, None, None, None, None, None, None],
        # tarea sin fecha de fin planificada (obligatoria) -> cuarentena
        ["T-008", "Soporte post go-live", "Dani", dt.datetime(2026, 10, 1), None,
         None, "Pendiente", 40, 0, "No", "", "No", ""],
    ]
    for row in rows:
        ws.append(row)

    return _to_bytes(wb)


@pytest.fixture
def plan_with_stale_formula() -> bytes:
    """Fichero cuya fecha de fin es una fórmula sin valor cacheado."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Tasks"
    ws.append(["Task ID", "Task", "Planned End", "Status"])
    ws.append(["T-001", "Tarea normal", dt.datetime(2026, 6, 20), "Done"])
    ws.append(["T-002", "Tarea calculada", "=C2+30", "In Progress"])
    return _to_bytes(wb)


@pytest.fixture
def clean_resources() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Recursos"
    ws.append(["Recurso", "Rol", "Dedicacion", "Dias Ausencia", "Recurso Clave"])
    ws.append(["Ana", "Analista", 100, 0, "No"])
    ws.append(["Beto", "Developer", 80, 0, "No"])
    ws.append(["Carla", "Tech Lead", 120, 5, "Sí"])
    ws.append(["Dani", "Developer", 70, 0, "No"])
    return _to_bytes(wb)


@pytest.fixture
def clean_budget() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Presupuesto"
    ws.append(["Concepto", "Importe Planificado", "Importe Real", "Moneda"])
    ws.append(["Desarrollo", 120000, 141000, "EUR"])
    ws.append(["Licencias", 30000, 30000, "EUR"])
    return _to_bytes(wb)


@pytest.fixture
def risks_book() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Riesgos"
    ws.append(["Risk ID", "Descripcion", "Probabilidad", "Impacto", "Estado", "Responsable"])
    ws.append(["R-01", "Dependencia de integración externa", "Alta", "Alto", "Abierto", "Ana"])
    ws.append(["R-02", "Disponibilidad del Tech Lead", "Media", "Alto", "Mitigando", "Ana"])
    ws.append(["R-03", "Cambio de alcance del cliente", "Baja", "Medio", "Cerrado", "Beto"])
    return _to_bytes(wb)
