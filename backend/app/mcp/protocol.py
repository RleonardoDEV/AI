"""Reglas del protocolo MCP sobre HTTP, sin nada de la aplicación.

Atiende la revisión 2026-07-28, en la que cada petición se basta sola, y las anteriores,
que empiezan con `initialize`. En ninguna se guarda una sesión.
https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

MODERN = "2026-07-28"
# De más nueva a más antigua. La primera es la que se ofrece si piden otra. La de marzo
# de 2025 no está: obligaba a aceptar varios mensajes juntos en una sola petición.
LEGACY = ("2025-11-25", "2025-06-18")
SUPPORTED = (MODERN, *LEGACY)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
HEADER_MISMATCH = -32020
UNSUPPORTED_VERSION = -32022

_PREFIX = "io.modelcontextprotocol"
_VERSION_KEY = f"{_PREFIX}/protocolVersion"
_CAPABILITIES_KEY = f"{_PREFIX}/clientCapabilities"
SERVER_KEY = f"{_PREFIX}/serverInfo"
# El parámetro que se repite en la cabecera `Mcp-Name`.
_NAMED = {"tools/call": "name", "prompts/get": "name", "resources/read": "uri"}


class RpcError(Exception):
    """Fallo del protocolo. El de una herramienta no lo es: va dentro del resultado."""

    def __init__(
        self, code: int, message: str, *, status: int = 400, data: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.data = code, message, status, data


@dataclass(frozen=True, slots=True)
class Call:
    method: str
    params: dict[str, Any] = field(default_factory=dict)
    id: str | int | None = None
    version: str = LEGACY[-1]

    @property
    def is_modern(self) -> bool:
        return self.version == MODERN

    @property
    def is_notification(self) -> bool:
        return self.id is None


def parse(raw: bytes) -> dict[str, Any]:
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise RpcError(PARSE_ERROR, "El cuerpo no es JSON.") from error
    if not isinstance(message, dict):
        raise RpcError(INVALID_REQUEST, "Se espera un solo mensaje JSON-RPC por petición.")
    return message


def message_id(message: Mapping[str, Any]) -> str | int | None:
    """Solo si vale: un identificador con otra forma no se puede devolver."""
    found = message.get("id")
    return found if isinstance(found, str | int) and not isinstance(found, bool) else None


def _decoded(value: str | None) -> str | None:
    """Los nombres con caracteres que no caben en una cabecera llegan en Base64."""
    if value is None or not (value.startswith("=?base64?") and value.endswith("?=")):
        return value
    try:
        return base64.b64decode(value[9:-2], validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        return None


def _unsupported(requested: str) -> RpcError:
    return RpcError(
        UNSUPPORTED_VERSION,
        "Versión del protocolo no admitida.",
        data={"supported": list(SUPPORTED), "requested": requested},
    )


def _check_envelope(method: str, params: Mapping[str, Any], headers: Mapping[str, str]) -> str:
    """Lo que dicen las cabeceras tiene que ser lo que dice el cuerpo.

    Un intermediario decide con las cabeceras y el servidor con el cuerpo: si se
    permitiera que no coincidieran, uno autorizaría una cosa y el otro haría otra.
    """
    meta = params.get("_meta")
    missing = [k for k in (_VERSION_KEY, _CAPABILITIES_KEY) if k not in (meta or {})]
    if not isinstance(meta, dict) or missing:
        raise RpcError(INVALID_PARAMS, f"Falta en params._meta: {', '.join(missing)}.")
    version = meta[_VERSION_KEY]
    if headers.get("mcp-protocol-version") != version:
        raise RpcError(HEADER_MISMATCH, "MCP-Protocol-Version no coincide con el cuerpo.")
    if headers.get("mcp-method") != method:
        raise RpcError(HEADER_MISMATCH, "Mcp-Method no coincide con el cuerpo.")
    if (key := _NAMED.get(method)) and _decoded(headers.get("mcp-name")) != params.get(key):
        raise RpcError(HEADER_MISMATCH, "Mcp-Name no coincide con el cuerpo.")
    if version != MODERN:
        raise _unsupported(str(version))
    return MODERN


def read_call(message: Mapping[str, Any], headers: Mapping[str, str]) -> Call | None:
    """La llamada, ya comprobada. None si es una respuesta: aquí nunca se pregunta nada.

    `headers`, con los nombres en minúsculas.
    """
    if message.get("jsonrpc") != "2.0":
        raise RpcError(INVALID_REQUEST, "Falta jsonrpc: 2.0.")
    method = message.get("method")
    if method is None and ("result" in message or "error" in message):
        return None
    params = message.get("params", {})
    if not isinstance(method, str) or not isinstance(params, dict):
        raise RpcError(INVALID_REQUEST, "La petición no tiene la forma esperada.")
    identifier = message_id(message)
    if identifier is None and "id" in message:
        raise RpcError(INVALID_REQUEST, "El identificador no es válido.")

    stated = headers.get("mcp-protocol-version")
    meta = params.get("_meta")
    speaks_modern = isinstance(meta, dict) and _VERSION_KEY in meta
    if method != "initialize" and (speaks_modern or stated == MODERN):
        if identifier is None:
            # Una notificación no se contesta: tampoco para decir que está mal hecha.
            return Call(method, params, None, MODERN)
        return Call(method, params, identifier, _check_envelope(method, params, headers))
    if stated is not None and stated not in SUPPORTED:
        raise _unsupported(stated)
    # Sin cabecera es un cliente anterior: solo la exigen las revisiones nuevas.
    return Call(method, params, identifier, stated or LEGACY[-1])


def negotiate(requested: object) -> str:
    """Versión para un cliente que empieza con `initialize`: la suya, o la más cercana."""
    return requested if isinstance(requested, str) and requested in LEGACY else LEGACY[0]


def success(call: Call, result: Mapping[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": call.id, "result": dict(result)}


def failure(identifier: str | int | None, error: RpcError) -> dict[str, Any]:
    body: dict[str, Any] = {"code": error.code, "message": error.message}
    if error.data is not None:
        body["data"] = dict(error.data)
    return {"jsonrpc": "2.0", "id": identifier, "error": body}
