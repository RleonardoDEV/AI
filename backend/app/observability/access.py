"""Registro de peticiones y cabeceras comunes de la API.

Es un middleware ASGI «a pelo» a propósito. El que ofrece Starlette con
`@app.middleware("http")` lanza una excepción cada vez que alguien cambia de pantalla
sin esperar la respuesta, y llena el registro de errores que no lo son.
"""

from __future__ import annotations

import time
import uuid

import structlog
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = structlog.get_logger(__name__)


class AccessLog:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()

        async def answer(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-Id"] = request_id
                if scope["path"].startswith("/api/"):
                    headers.setdefault("Cache-Control", "no-store")
                    headers["X-Content-Type-Options"] = "nosniff"
                    log.info(
                        "http.request",
                        method=scope["method"],
                        # La plantilla de la ruta, no la URL: puede llevar un token.
                        route=getattr(scope.get("route"), "path", "?"),
                        status=message["status"],
                        ms=round((time.perf_counter() - started) * 1000, 1),
                    )
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            await self.app(scope, receive, answer)
