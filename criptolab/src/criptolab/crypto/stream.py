"""Cifrado autenticado en flujo: construcción STREAM con ChaCha20-Poly1305.

Problema: un AEAD (AES-GCM, ChaCha20-Poly1305) autentica un mensaje entero en
memoria. Para cifrar un archivo de 50 GB hay que trocearlo, y trocear sin
cuidado abre ataques que el AEAD por sí solo no impide:

* reordenar trozos           → el contador forma parte del nonce;
* quitar trozos del final    → el último trozo lleva una marca de "final" en el
                               nonce, así que un archivo truncado nunca termina
                               en un trozo marcado como final;
* añadir trozos tras el final → el trozo final auténtico deja de ser el último.

Es la construcción STREAM de Hoang, Reyhanitabar, Rogaway y Vizár (CRYPTO
2015), la misma idea que usan age y Tink. Nonce de 96 bits:

    nonce = contador (11 bytes, big-endian) || marca_final (1 byte: 0x00 | 0x01)

La clave del flujo es única por archivo (se deriva con una sal aleatoria), así
que el contador puede empezar en cero sin riesgo de reutilizar un nonce.
"""

from __future__ import annotations

from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

from criptolab.errors import DecryptionError, ParameterError

TAG_SIZE = 16
KEY_SIZE = 32
DEFAULT_CHUNK_SIZE = 64 * 1024
MIN_CHUNK_SIZE = 16
MAX_CHUNK_SIZE = 16 * 1024 * 1024
_COUNTER_BYTES = 11
_MAX_COUNTER = (1 << (8 * _COUNTER_BYTES)) - 1


def validate_chunk_size(chunk_size: int) -> None:
    if not MIN_CHUNK_SIZE <= chunk_size <= MAX_CHUNK_SIZE:
        raise ParameterError(
            f"tamaño de trozo fuera de rango ({MIN_CHUNK_SIZE}..{MAX_CHUNK_SIZE} bytes)"
        )


def chunk_nonce(counter: int, last: bool) -> bytes:
    if not 0 <= counter <= _MAX_COUNTER:
        raise ParameterError("contador de trozos agotado")
    return counter.to_bytes(_COUNTER_BYTES, "big") + (b"\x01" if last else b"\x00")


def read_exact(src: BinaryIO, size: int) -> bytes:
    """Lee `size` bytes salvo que se alcance el final (tolera lecturas parciales de tuberías)."""
    parts: list[bytes] = []
    remaining = size
    while remaining > 0:
        part = src.read(remaining)
        if not part:
            break
        parts.append(part)
        remaining -= len(part)
    return b"".join(parts)


def encrypt_stream(
    key: bytes,
    src: BinaryIO,
    dst: BinaryIO,
    *,
    aad: bytes = b"",
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> int:
    """Cifra `src` en `dst`. Devuelve el número de bytes de texto claro procesados.

    Todos los trozos salvo el último van llenos. El último puede ir lleno, y
    solo puede ir vacío si todo el mensaje está vacío.
    """
    validate_chunk_size(chunk_size)
    aead = ChaCha20Poly1305(key)
    counter = 0
    total = 0
    current = read_exact(src, chunk_size)
    while True:
        if len(current) < chunk_size:
            last, following = True, b""
        else:
            # Leemos por adelantado para saber si `current` es el último.
            following = read_exact(src, chunk_size)
            last = not following
        dst.write(aead.encrypt(chunk_nonce(counter, last), current, aad))
        total += len(current)
        if last:
            return total
        current = following
        counter += 1


def decrypt_stream(
    key: bytes,
    src: BinaryIO,
    dst: BinaryIO,
    *,
    aad: bytes = b"",
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> int:
    """Descifra y verifica trozo a trozo. Devuelve los bytes de texto claro escritos.

    AVISO: los trozos se escriben en `dst` a medida que se verifican, antes de
    haber visto el final del archivo. Si se lanza DecryptionError, lo escrito
    hasta ese momento NO es fiable y debe descartarse; `container.decrypt_file`
    lo hace escribiendo en un temporal que solo se renombra si todo es válido.
    """
    validate_chunk_size(chunk_size)
    aead = ChaCha20Poly1305(key)
    sealed_size = chunk_size + TAG_SIZE
    counter = 0
    total = 0
    current = read_exact(src, sealed_size)
    while True:
        if len(current) < sealed_size:
            last, following = True, b""
        else:
            following = read_exact(src, sealed_size)
            last = not following
        if len(current) < TAG_SIZE:
            raise DecryptionError("datos cifrados truncados o manipulados")
        try:
            plaintext = aead.decrypt(chunk_nonce(counter, last), current, aad)
        except InvalidTag:
            raise DecryptionError(
                "fallo de autenticación: clave incorrecta o datos manipulados"
            ) from None
        if last and not plaintext and counter > 0:
            # Nuestro cifrador nunca produce un trozo final vacío tras otros trozos.
            raise DecryptionError("trozo final vacío no permitido")
        dst.write(plaintext)
        total += len(plaintext)
        if last:
            return total
        current = following
        counter += 1
