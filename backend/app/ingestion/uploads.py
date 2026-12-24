"""Comprobaciones comunes a cualquier fichero que sube una persona."""

from __future__ import annotations

import io
import re
import zipfile

from app.errors import InvalidError

MAX_BYTES = 10 * 1024 * 1024
# Los formatos de Office son un zip: uno pequeño puede descomprimirse en gigas.
_MAX_UNCOMPRESSED = 200 * 1024 * 1024


def check_size(payload: bytes) -> None:
    if not payload:
        raise InvalidError("El fichero está vacío.")
    if len(payload) > MAX_BYTES:
        raise InvalidError(f"El fichero supera los {MAX_BYTES // 1024 // 1024} MB.")


def check_archive(payload: bytes, expected: str) -> None:
    """`expected` completa el mensaje: «un Excel válido (.xlsx)»."""
    check_size(payload)
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            size = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise InvalidError(f"El fichero no es {expected}.") from exc
    if size > _MAX_UNCOMPRESSED:
        raise InvalidError("El fichero es demasiado grande al descomprimirlo.")


def base_name(filename: str | None, default: str) -> str:
    """Solo el nombre: algunos navegadores envían también la carpeta."""
    return re.split(r"[\\/]", filename or "")[-1].strip()[:200] or default
