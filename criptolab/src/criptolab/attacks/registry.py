"""Catálogo de demostraciones del laboratorio."""

from __future__ import annotations

from collections.abc import Callable

from criptolab.attacks import (
    cbc_bitflip,
    ecb,
    length_extension,
    mersenne,
    nonce_reuse,
    padding_oracle,
    rsa_attacks,
    timing,
    unsalted_hashes,
)
from criptolab.attacks.common import DemoReport
from criptolab.errors import ParameterError

DEMOS: dict[str, tuple[str, Callable[[], DemoReport]]] = {
    "ecb": ("Patrones de ECB y descifrado byte a byte", ecb.demo),
    "oraculo-relleno": ("Oráculo de relleno contra AES-CBC", padding_oracle.demo),
    "cbc-volteo-bits": ("Manipulación de bits en AES-CBC", cbc_bitflip.demo),
    "reuso-nonce": ("Reutilización de nonce en AES-CTR", nonce_reuse.demo),
    "extension-longitud": ("Extensión de longitud contra SHA-256", length_extension.demo),
    "temporizacion": ("Ataque de temporización", timing.demo),
    "mersenne": ("Predicción del generador `random`", mersenne.demo),
    "rsa": ("RSA de libro: seis ataques clásicos", rsa_attacks.demo),
    "hash-sin-sal": ("Contraseñas con hash rápido y sin sal", unsalted_hashes.demo),
}


def run(demo_id: str) -> DemoReport:
    try:
        _, function = DEMOS[demo_id]
    except KeyError:
        known = ", ".join(DEMOS)
        raise ParameterError(f"demo desconocida: {demo_id!r} (disponibles: {known})") from None
    return function()
