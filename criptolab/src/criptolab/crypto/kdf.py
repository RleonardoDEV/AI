"""Derivación de claves a partir de contraseñas (KDF de memoria dura).

Una contraseña humana tiene poca entropía. Lo único que podemos hacer es que
cada intento de adivinarla sea CARO: un KDF de memoria dura (Argon2id, scrypt)
obliga al atacante a gastar tiempo y RAM por cada intento, lo que neutraliza
buena parte de la ventaja de las GPU y los ASIC.

Los parámetros se guardan junto al dato protegido (cabecera .clab o cadena PHC)
y por eso se validan SIEMPRE contra unos máximos antes de derivar: si no, un
archivo malicioso podría pedir 64 GiB de memoria y tumbar el proceso antes de
que se pueda comprobar ninguna autenticación (denegación de servicio).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import IntEnum
from functools import cache
from typing import ClassVar

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from criptolab.errors import ParameterError

SALT_SIZE = 16

# Límites duros. Protegen al que DESCIFRA frente a parámetros hostiles.
MAX_MEMORY_KIB = 1024 * 1024  # 1 GiB
MAX_ITERATIONS = 64
MAX_LANES = 16
MAX_SCRYPT_LOG2_N = 24
MAX_SCRYPT_R = 32
MAX_SCRYPT_P = 16
MAX_SCRYPT_MEMORY = 1024 * 1024 * 1024  # 1 GiB (128 · r · N bytes)


class KdfId(IntEnum):
    ARGON2ID = 1
    SCRYPT = 2


@dataclass(frozen=True, slots=True)
class Argon2idParams:
    """Parámetros de Argon2id.

    Por defecto, la segunda configuración recomendada de RFC 9106 §4:
    t=3 pasadas, p=4 carriles, m=64 MiB.
    """

    memory_kib: int = 64 * 1024
    iterations: int = 3
    lanes: int = 4

    kdf_id: ClassVar[KdfId] = KdfId.ARGON2ID

    def validate(self) -> None:
        if not 1 <= self.lanes <= MAX_LANES:
            raise ParameterError(f"Argon2id: carriles fuera de rango (1..{MAX_LANES})")
        if not 1 <= self.iterations <= MAX_ITERATIONS:
            raise ParameterError(f"Argon2id: iteraciones fuera de rango (1..{MAX_ITERATIONS})")
        # La especificación exige al menos 8 KiB por carril.
        if not 8 * self.lanes <= self.memory_kib <= MAX_MEMORY_KIB:
            raise ParameterError(
                f"Argon2id: memoria fuera de rango ({8 * self.lanes}..{MAX_MEMORY_KIB} KiB)"
            )

    def describe(self) -> str:
        return f"Argon2id (m={self.memory_kib} KiB, t={self.iterations}, p={self.lanes})"


@dataclass(frozen=True, slots=True)
class ScryptParams:
    """Parámetros de scrypt. Por defecto N=2^17, r=8, p=1 (128 MiB, recomendación OWASP)."""

    log2_n: int = 17
    r: int = 8
    p: int = 1

    kdf_id: ClassVar[KdfId] = KdfId.SCRYPT

    def validate(self) -> None:
        if not 1 <= self.log2_n <= MAX_SCRYPT_LOG2_N:
            raise ParameterError(f"scrypt: log2(N) fuera de rango (1..{MAX_SCRYPT_LOG2_N})")
        if not 1 <= self.r <= MAX_SCRYPT_R:
            raise ParameterError(f"scrypt: r fuera de rango (1..{MAX_SCRYPT_R})")
        if not 1 <= self.p <= MAX_SCRYPT_P:
            raise ParameterError(f"scrypt: p fuera de rango (1..{MAX_SCRYPT_P})")
        if 128 * self.r * (1 << self.log2_n) > MAX_SCRYPT_MEMORY:
            raise ParameterError("scrypt: la memoria requerida supera 1 GiB")

    def describe(self) -> str:
        return f"scrypt (N=2^{self.log2_n}, r={self.r}, p={self.p})"


KdfParams = Argon2idParams | ScryptParams


def encode_password(password: str) -> bytes:
    """Convierte una contraseña a bytes de forma estable entre sistemas.

    Normaliza a NFC: la misma "ñ" puede llegar compuesta (U+00F1) o
    descompuesta (n + U+0303) según el sistema operativo o el teclado, y sin
    normalizar serían contraseñas distintas (RFC 8265, perfil OpaqueString).
    """
    return unicodedata.normalize("NFC", password).encode("utf-8")


def derive_key(password: bytes, salt: bytes, params: KdfParams, length: int = 32) -> bytes:
    """Deriva `length` bytes de clave. Valida los parámetros antes de gastar recursos."""
    params.validate()
    if len(salt) < 8:
        raise ParameterError("la sal debe tener al menos 8 bytes")
    if isinstance(params, Argon2idParams):
        return Argon2id(
            salt=salt,
            length=length,
            iterations=params.iterations,
            lanes=params.lanes,
            memory_cost=params.memory_kib,
        ).derive(password)
    return Scrypt(salt=salt, length=length, n=1 << params.log2_n, r=params.r, p=params.p).derive(
        password
    )


@cache
def argon2_available() -> bool:
    """Argon2id requiere OpenSSL >= 3.2 en el backend de `cryptography`."""
    try:
        Argon2id(salt=b"\x00" * 8, length=32, iterations=1, lanes=1, memory_cost=8).derive(b"x")
    except UnsupportedAlgorithm:
        return False
    return True


def default_params() -> KdfParams:
    """Argon2id si el backend lo soporta; si no, scrypt."""
    return Argon2idParams() if argon2_available() else ScryptParams()
