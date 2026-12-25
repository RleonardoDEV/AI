"""Punto de entrada del conector MCP: `/mcp`, fuera de la API de la aplicación."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlsplit

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.context import AppContext, Ctx, Db
from app.errors import RateLimitError
from app.mcp import protocol
from app.mcp.protocol import INTERNAL_ERROR, INVALID_REQUEST, RpcError
from app.mcp.server import answer
from app.models import TokenKind
from app.services.tokens import resolve_token
from app.web import public_origin

log = structlog.get_logger(__name__)
router = APIRouter(include_in_schema=False)

# Una consulta son unas pocas líneas.
_MAX_BODY = 64 * 1024
_NO_KEY = "Falta una clave válida. Crea una en Ajustes, en «Conectar otras aplicaciones»."


def _reply(body: dict[str, Any], status: int = 200, **headers: str) -> JSONResponse:
    return JSONResponse(body, status, {"Cache-Control": "no-store", **headers})


def _refuse(message: str, status: int, **headers: str) -> JSONResponse:
    return _reply(protocol.failure(None, RpcError(INVALID_REQUEST, message)), status, **headers)


def _is_known_origin(request: Request, context: AppContext) -> bool:
    """Una web ajena no puede usar el navegador de alguien para llegar hasta aquí.

    Las aplicaciones no envían `Origin`; solo lo hacen los navegadores.
    """
    origin = request.headers.get("origin")
    if origin is None:
        return True
    own = {public_origin(request, context.settings), str(request.base_url).rstrip("/")}
    allowed = own | set(context.settings.cors_origin_list)
    return urlsplit(origin).netloc != "" and origin in allowed


async def _read_body(request: Request) -> bytes | None:
    """El cuerpo, o None si se pasa del límite. No se fía del tamaño que se declara."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY:
            return None
    return bytes(body)


@router.api_route("/mcp", methods=["GET", "DELETE", "PUT", "PATCH"])
async def only_post() -> Response:
    """Sin sesiones ni avisos del servidor, no hay nada que abrir ni que cerrar.

    Hace falta decirlo: si no, un GET recibiría la página de la aplicación.
    """
    return _refuse("Este conector solo admite POST.", 405, Allow="POST")


@router.post("/mcp")
async def serve(request: Request, context: Ctx, db: Db) -> Response:
    if not _is_known_origin(request, context):
        return _refuse("Origen no admitido.", 403)
    scheme, _, secret = request.headers.get("authorization", "").partition(" ")
    is_bearer = scheme.lower() == "bearer"
    principal = await resolve_token(db, secret.strip(), TokenKind.MCP) if is_bearer else None
    if principal is None:
        return _refuse(_NO_KEY, 401, **{"WWW-Authenticate": "Bearer"})
    try:
        context.mcp_limiter.check(str(principal.user.id))
    except RateLimitError:
        return _refuse("Demasiadas consultas seguidas. Espera unos minutos.", 429)

    raw = await _read_body(request)
    if raw is None:
        return _refuse("La petición es demasiado grande.", 413)
    message: dict[str, Any] = {}
    call = None
    started = time.perf_counter()
    try:
        message = protocol.parse(raw)
        call = protocol.read_call(message, request.headers)
        if call is None or call.is_notification:
            return Response(status_code=202)
        result = await answer(
            context, db, principal, call, public_origin(request, context.settings)
        )
    except RpcError as error:
        # Para un cliente anterior, un 404 significa que su sesión ha terminado.
        is_old = call is not None and not call.is_modern
        body = protocol.failure(protocol.message_id(message), error)
        return _reply(body, 200 if is_old else error.status)
    except Exception:
        log.exception("mcp.failed", method=call.method if call else None)
        failed = RpcError(INTERNAL_ERROR, "Algo ha fallado al consultarlo. Prueba otra vez.")
        return _reply(protocol.failure(protocol.message_id(message), failed))
    # Qué se ha consultado y no con qué palabras: los argumentos los escribe alguien.
    log.info(
        "mcp.call",
        method=call.method,
        tool=call.params.get("name") if call.method == "tools/call" else None,
        is_error=bool(result.get("isError")),
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return _reply(protocol.success(call, result))
