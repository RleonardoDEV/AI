"""Errores de aplicación con mensajes que se pueden enseñar al usuario."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm.exc import StaleDataError


class AppError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class UnauthorizedError(AppError):
    status = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status = 403
    code = "forbidden"


class NotFoundError(AppError):
    status = 404
    code = "not_found"


class ConflictError(AppError):
    status = 409
    code = "conflict"


class InvalidError(AppError):
    status = 422
    code = "invalid"


class RateLimitError(AppError):
    status = 429
    code = "too_many_requests"


class UnavailableError(AppError):
    status = 503
    code = "unavailable"


# Los mensajes de Pydantic están en inglés y hablan de tipos, no de campos.
_MESSAGES = {
    "missing": "es obligatorio",
    "string_too_short": "es demasiado corto",
    "string_too_long": "es demasiado largo",
    "greater_than_equal": "es demasiado bajo",
    "less_than_equal": "es demasiado alto",
    "date_from_datetime_parsing": "no es una fecha válida",
    "date_parsing": "no es una fecha válida",
    "float_parsing": "no es un número",
    "int_parsing": "no es un número entero",
    "enum": "no es uno de los valores admitidos",
    "literal_error": "no es uno de los valores admitidos",
    "extra_forbidden": "no se reconoce",
}


def _describe(error: Any) -> str:
    parts = [str(p) for p in error.get("loc", ()) if p not in ("body", "query", "path")]
    kind = error.get("type", "")
    if kind == "value_error":
        text = str(error.get("msg", ""))
        if text.startswith("value is not a valid email"):
            return "Escribe un correo válido, como nombre@empresa.com."
        # Los demás los escribe la propia aplicación: ya están en español.
        return text.removeprefix("Value error, ")
    field = parts[-1] if parts else "La petición"
    return f"«{field}» {_MESSAGES.get(kind, 'no es válido')}."


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"detail": exc.message, "code": exc.code}, status_code=exc.status)

    @app.exception_handler(StaleDataError)
    async def _stale(_request: Request, _exc: StaleDataError) -> JSONResponse:
        # Dos personas guardaron lo mismo a la vez: gana la primera.
        return JSONResponse(
            {
                "detail": "Alguien lo ha cambiado mientras lo editabas. Recarga antes de guardar.",
                "code": "version",
            },
            status_code=409,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        # No se devuelve la entrada: puede contener una contraseña.
        fields = [".".join(str(p) for p in e.get("loc", ())[1:]) for e in errors]
        return JSONResponse(
            {
                "detail": _describe(errors[0]) if errors else "La petición no es válida.",
                "code": "invalid",
                "fields": fields,
            },
            status_code=422,
        )
