"""Punto de entrada de la API.

uvicorn app.main:app
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
from collections.abc import AsyncIterator

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from starlette.types import Receive, Scope, Send

from app.api.mcp import router as mcp_router
from app.api.share import router as share_router
from app.api.v1.router import api_router
from app.auth.entra import EntraClient
from app.auth.sessions import CLIENT_HEADER
from app.brand import APP_NAME, APP_VERSION, TAGLINE
from app.config import AppEnv, Settings, get_settings
from app.context import AppContext
from app.db import Database
from app.errors import install_error_handlers
from app.llm.factory import build_llm
from app.migrate import upgrade_database
from app.models import AppUser, Tenant
from app.observability.access import AccessLog
from app.observability.logging import configure_logging
from app.services.maintenance import maintenance_loop
from app.services.routine_runs import routine_loop
from app.stopping import on_stop_signal
from app.web import mount_web

log = structlog.get_logger(__name__)


class ApiCors(CORSMiddleware):
    """Permisos para las aplicaciones nativas, que llaman a la API desde otro origen.

    Solo en la API: añade `Vary: Origin` a cada respuesta, y con esa cabecera Safari no
    aprovecha la letra que ya ha pedido por adelantado y la descarga otra vez.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            await super().__call__(scope, receive, send)
        else:
            await self.app(scope, receive, send)


async def _prepare_setup_code(context: AppContext) -> None:
    """Fuera de local, la primera cuenta exige un código que solo ve el servidor."""
    if context.settings.app_env is AppEnv.LOCAL:
        return
    async with context.db.sessions() as db:
        accounts = await db.scalar(
            select(func.count())
            .select_from(AppUser)
            .join(Tenant, Tenant.id == AppUser.tenant_id)
            .where(Tenant.is_demo.is_(False))
        )
    if not accounts:
        context.setup_code = secrets.token_hex(4)
        log.warning("setup.pending", setup_code=context.setup_code)


def create_app(context: AppContext | None = None, *, background: bool = True) -> FastAPI:
    settings: Settings = context.settings if context else get_settings()
    configure_logging(settings.log_level, json_output=settings.app_env is not AppEnv.LOCAL)
    ctx = context or AppContext(
        settings=settings,
        db=Database(settings.database_url),
        llm=build_llm(settings),
        entra=EntraClient(settings) if settings.uses_entra else None,
    )

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await upgrade_database(ctx.db)
        await _prepare_setup_code(ctx)
        loops = (maintenance_loop, routine_loop) if background else ()
        workers = [asyncio.create_task(loop(ctx)) for loop in loops]
        with on_stop_signal(ctx.events.close):
            yield
        for worker in workers:
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker
        if ctx.llm is not None:
            await ctx.llm.close()
        if ctx.entra is not None:
            await ctx.entra.close()
        await ctx.db.dispose()

    app = FastAPI(
        title=f"{APP_NAME} API",
        description=TAGLINE,
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url="/api/docs" if settings.app_env is AppEnv.LOCAL else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env is AppEnv.LOCAL else None,
    )
    app.state.context = ctx
    install_error_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        ApiCors,
        allow_origins=settings.cors_origin_list,
        # Las apps nativas se identifican con cabecera, no con cookie.
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["authorization", "content-type", CLIENT_HEADER],
        expose_headers=["content-disposition"],
        max_age=600,
    )

    app.add_middleware(AccessLog)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> JSONResponse:
        try:
            async with ctx.db.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception:
            log.exception("healthz.database_unavailable")
            return JSONResponse({"status": "error"}, status_code=503)
        return JSONResponse({"status": "ok", "version": APP_VERSION})

    app.include_router(api_router)
    app.include_router(mcp_router)
    app.include_router(share_router)
    mount_web(app, settings.web_dist)
    return app


def __getattr__(name: str) -> FastAPI:
    # `app` se construye al pedirla: importar este módulo en un test no debe
    # leer la configuración del entorno ni abrir una base de datos.
    if name == "app":
        return create_app()
    raise AttributeError(name)
