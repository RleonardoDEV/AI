"""Contraseñas de un solo uso: HOTP (RFC 4226) y TOTP (RFC 6238).

Es el algoritmo de Google Authenticator, Authy, FreeOTP, etc.:

    HOTP(K, C) = Truncar(HMAC-SHA1(K, C)) mod 10^dígitos
    TOTP(K, t) = HOTP(K, floor((t - T0) / periodo))

El secreto K se comparte UNA vez (normalmente con un código QR que contiene un
URI `otpauth://`) y a partir de ahí servidor y móvil calculan los mismos
códigos sin comunicarse.

Detalles de seguridad que la verificación respeta:
* comparación en tiempo constante (`hmac.compare_digest`);
* ventana de tolerancia pequeña (±1 periodo) para relojes desajustados;
* devuelve el paso temporal aceptado para que el llamante pueda rechazar la
  REUTILIZACIÓN del mismo código (RFC 6238 §5.2).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
import struct
import time
import urllib.parse
from typing import Literal

from criptolab.errors import FormatError, ParameterError

Algorithm = Literal["SHA1", "SHA256", "SHA512"]
_DIGESTS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}
DEFAULT_SECRET_BYTES = 20  # 160 bits, la longitud recomendada por RFC 4226 §4


def _check(digits: int, algorithm: str) -> None:
    if not 6 <= digits <= 8:
        raise ParameterError("el número de dígitos debe estar entre 6 y 8")
    if algorithm not in _DIGESTS:
        raise ParameterError(f"algoritmo no soportado: {algorithm}")


def hotp(secret: bytes, counter: int, *, digits: int = 6, algorithm: Algorithm = "SHA1") -> str:
    _check(digits, algorithm)
    if not 0 <= counter < 2**64:
        raise ParameterError("el contador debe caber en 64 bits")
    mac = hmac.new(secret, struct.pack(">Q", counter), _DIGESTS[algorithm]).digest()
    # Truncado dinámico (RFC 4226 §5.3): los 4 bits bajos del último byte eligen
    # el desplazamiento; se toman 31 bits para evitar ambigüedades de signo.
    offset = mac[-1] & 0x0F
    code = int.from_bytes(mac[offset : offset + 4], "big") & 0x7FFFFFFF
    return str(code % 10**digits).zfill(digits)


def time_step(at: float, *, period: int = 30, t0: int = 0) -> int:
    if period <= 0:
        raise ParameterError("el periodo debe ser positivo")
    return int((at - t0) // period)


def totp(
    secret: bytes,
    at: float | None = None,
    *,
    period: int = 30,
    digits: int = 6,
    algorithm: Algorithm = "SHA1",
) -> str:
    now = time.time() if at is None else at
    return hotp(secret, time_step(now, period=period), digits=digits, algorithm=algorithm)


def verify_totp(
    secret: bytes,
    code: str,
    at: float | None = None,
    *,
    window: int = 1,
    period: int = 30,
    digits: int = 6,
    algorithm: Algorithm = "SHA1",
) -> int | None:
    """Devuelve el paso temporal que coincide (para impedir reutilización) o None.

    Recorre TODA la ventana aunque haya acierto temprano, para que el tiempo de
    respuesta no revele en qué posición de la ventana estaba el código.
    """
    if not 0 <= window <= 10:
        raise ParameterError("la ventana debe estar entre 0 y 10 periodos")
    normalized = code.replace(" ", "")
    now = time.time() if at is None else at
    current = time_step(now, period=period)
    accepted: int | None = None
    for step in range(current - window, current + window + 1):
        if step < 0:
            continue
        expected = hotp(secret, step, digits=digits, algorithm=algorithm)
        if hmac.compare_digest(expected.encode(), normalized.encode()) and accepted is None:
            accepted = step
    return accepted


def generate_secret(nbytes: int = DEFAULT_SECRET_BYTES) -> str:
    """Secreto aleatorio en Base32 sin relleno (el formato que esperan las apps)."""
    if nbytes < 16:
        raise ParameterError("el secreto debe tener al menos 128 bits")
    return base64.b32encode(secrets.token_bytes(nbytes)).decode("ascii").rstrip("=")


def decode_secret(encoded: str) -> bytes:
    """Acepta el Base32 tal y como lo muestran las apps: espacios, minúsculas, sin relleno."""
    cleaned = encoded.replace(" ", "").replace("-", "").upper()
    try:
        secret = base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))
    except binascii.Error:
        raise FormatError("el secreto no es Base32 válido") from None
    if not secret:
        raise FormatError("secreto vacío")
    return secret


def provisioning_uri(
    secret_b32: str,
    account: str,
    issuer: str,
    *,
    period: int = 30,
    digits: int = 6,
    algorithm: Algorithm = "SHA1",
) -> str:
    """URI `otpauth://totp/...` (formato "Key Uri" de Google Authenticator) para el QR."""
    _check(digits, algorithm)
    label = urllib.parse.quote(f"{issuer}:{account}", safe=":@")
    query = urllib.parse.urlencode(
        {
            "secret": secret_b32,
            "issuer": issuer,
            "algorithm": algorithm,
            "digits": digits,
            "period": period,
        }
    )
    return f"otpauth://totp/{label}?{query}"
