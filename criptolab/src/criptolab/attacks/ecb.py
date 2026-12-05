"""ECB: el modo que no oculta patrones (y cómo descifrarlo byte a byte).

En ECB cada bloque de 16 bytes se cifra por separado con la misma clave:
bloques iguales → cifrados iguales. Consecuencias:

1. Se ven los patrones del texto claro (el famoso "pingüino ECB").
2. Si el atacante puede anteponer datos a un secreto antes de que se cifre
   (cookies, tokens, mensajes reenviados), puede descifrar el secreto byte a
   byte SIN la clave: alinea el byte desconocido al final de un bloque y lo
   compara con un diccionario de 256 bloques candidatos.
"""

from __future__ import annotations

import hashlib
import os

from criptolab.attacks.common import (
    BLOCK,
    DemoReport,
    blocks,
    cbc_encrypt,
    ecb_encrypt,
    pkcs7_pad,
    preview,
)
from criptolab.errors import AttackError

# Un candado de 16 × 10 "píxeles". Cada píxel es un bloque AES entero.
PADLOCK = (
    "................",
    "......####......",
    ".....#....#.....",
    ".....#....#.....",
    "...##########...",
    "...####..####...",
    "...#####.####...",
    "...##########...",
    "...##########...",
    "................",
)
_PALETTE = "·#+x%@&*=~o"


def image_to_bytes(rows: tuple[str, ...]) -> bytes:
    colors = {".": b"\x00" * BLOCK, "#": b"\xff" * BLOCK}
    return b"".join(colors[c] for row in rows for c in row)


def render_blocks(data: bytes, width: int) -> list[str]:
    """Dibuja cada bloque cifrado como un carácter: mismo bloque → mismo carácter."""
    chunks = blocks(data)
    unique = list(dict.fromkeys(chunks))
    if len(unique) <= len(_PALETTE):
        symbol = {b: _PALETTE[i] for i, b in enumerate(unique)}
    else:  # todos distintos: el símbolo sale de un hash, parece ruido
        symbol = {b: _PALETTE[hashlib.sha256(b).digest()[0] % len(_PALETTE)] for b in unique}
    line = "".join(symbol[b] for b in chunks)
    return [line[i : i + width] for i in range(0, len(line), width)]


def has_repeated_blocks(ciphertext: bytes) -> bool:
    """Detector de ECB: con datos estructurados, ECB repite bloques; CBC/CTR no."""
    chunks = blocks(ciphertext)
    return len(set(chunks)) < len(chunks)


class EcbOracle:
    """Servicio vulnerable: cifra `datos_del_atacante || secreto` con AES-ECB."""

    def __init__(self, secret: bytes, key: bytes | None = None) -> None:
        self._secret = secret
        self._key = key or os.urandom(16)
        self.queries = 0

    def encrypt(self, attacker_data: bytes) -> bytes:
        self.queries += 1
        return ecb_encrypt(self._key, pkcs7_pad(attacker_data + self._secret))


def detect_block_size(oracle: EcbOracle) -> tuple[int, int]:
    """Devuelve (tamaño de bloque, longitud del secreto) observando saltos de longitud."""
    base = len(oracle.encrypt(b""))
    for extra in range(1, 65):
        grown = len(oracle.encrypt(b"A" * extra))
        if grown > base:
            return grown - base, base - extra
    raise AttackError("no se detectó un cifrado por bloques")


def byte_at_a_time(oracle: EcbOracle) -> bytes:
    block_size, secret_length = detect_block_size(oracle)
    if not has_repeated_blocks(oracle.encrypt(b"A" * 3 * block_size)):
        raise AttackError("el oráculo no usa ECB")
    recovered = b""
    for position in range(secret_length):
        filler = b"A" * (block_size - 1 - position % block_size)
        index = position // block_size
        target = blocks(oracle.encrypt(filler), block_size)[index]
        known = (filler + recovered)[-(block_size - 1) :]
        for candidate in range(256):
            probe = known + bytes([candidate])
            if oracle.encrypt(probe)[:block_size] == target:
                recovered += bytes([candidate])
                break
        else:
            raise AttackError(f"no se pudo recuperar el byte {position}")
    return recovered


def demo() -> DemoReport:
    report = DemoReport(
        id="ecb",
        title="ECB: patrones visibles y descifrado byte a byte",
        weakness="AES en modo ECB cifra bloques iguales en bloques iguales",
        lesson="nunca uses ECB; usa un AEAD (AES-GCM o ChaCha20-Poly1305) con nonce único",
    )
    key = os.urandom(16)
    image = image_to_bytes(PADLOCK)
    ecb_view = render_blocks(ecb_encrypt(key, image), 16)
    cbc_view = render_blocks(cbc_encrypt(key, os.urandom(16), image), 16)
    report.log("1) Una imagen de 16×10 píxeles (cada píxel es un bloque AES) cifrada en ECB y CBC:")
    report.log("")
    report.log(f"   {'original':<18}{'cifrada con ECB':<18}cifrada con CBC")
    for original, ecb_row, cbc_row in zip(PADLOCK, ecb_view, cbc_view, strict=True):
        report.log(f"   {original:<18}{ecb_row:<18}{cbc_row}")
    report.log("")
    report.log("   Con ECB el candado sigue a la vista: oculta los valores, no la forma.")
    report.log("")

    secret = b"Cookie: sesion=7f3a9c; usuario=admin; caduca=2027"
    oracle = EcbOracle(secret, key)
    block_size, length = detect_block_size(oracle)
    report.log("2) Un servicio cifra 'tus_datos || secreto' con AES-ECB y devuelve el resultado.")
    report.log(f"   Tamaño de bloque detectado: {block_size} bytes; longitud del secreto: {length}")
    recovered = byte_at_a_time(oracle)
    report.log(f"   Secreto recuperado sin la clave: {preview(recovered)!r}")
    report.log(f"   Consultas al oráculo: {oracle.queries} (≈128 por byte en promedio)")
    report.success = recovered == secret
    return report
