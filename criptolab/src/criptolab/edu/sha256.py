"""SHA-256 desde cero (FIPS 180-4), con acceso al estado interno.

Las constantes no están copiadas de la norma: se CALCULAN igual que la norma
las define, con aritmética entera exacta ("nada en la manga"):

    H0[i] = 32 primeros bits de la parte fraccionaria de √(primo_i),  i < 8
    K[i]  = 32 primeros bits de la parte fraccionaria de ∛(primo_i),  i < 64

Exponer el estado interno (los 8 registros de 32 bits) es justo lo que permite
el ataque de extensión de longitud (attacks/length_extension.py): el resumen
de SHA-256 ES su estado final, así que se puede "seguir hasheando" desde él.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence
from math import isqrt

BLOCK_SIZE = 64
DIGEST_SIZE = 32
_MASK = 0xFFFFFFFF


def _first_primes(count: int) -> list[int]:
    primes: list[int] = []
    candidate = 2
    while len(primes) < count:
        if all(candidate % p for p in primes if p * p <= candidate):
            primes.append(candidate)
        candidate += 1
    return primes


def _icbrt(n: int) -> int:
    """Raíz cúbica entera exacta (por defecto) mediante búsqueda binaria."""
    low, high = 0, 1 << (n.bit_length() // 3 + 1)
    while low < high:
        mid = (low + high + 1) // 2
        if mid**3 <= n:
            low = mid
        else:
            high = mid - 1
    return low


_PRIMES = _first_primes(64)
# floor(√p · 2^32) = isqrt(p · 2^64); quedarse con 32 bits = parte fraccionaria.
INITIAL_STATE: tuple[int, ...] = tuple(isqrt(p << 64) & _MASK for p in _PRIMES[:8])
K: tuple[int, ...] = tuple(_icbrt(p << 96) & _MASK for p in _PRIMES)


def _rotr(x: int, n: int) -> int:
    return ((x >> n) | (x << (32 - n))) & _MASK


def compress(state: Sequence[int], block: bytes) -> list[int]:
    """Función de compresión: procesa un bloque de 64 bytes sobre el estado."""
    w = list(struct.unpack(">16I", block))
    for t in range(16, 64):
        s0 = _rotr(w[t - 15], 7) ^ _rotr(w[t - 15], 18) ^ (w[t - 15] >> 3)
        s1 = _rotr(w[t - 2], 17) ^ _rotr(w[t - 2], 19) ^ (w[t - 2] >> 10)
        w.append((w[t - 16] + s0 + w[t - 7] + s1) & _MASK)
    a, b, c, d, e, f, g, h = state
    for t in range(64):
        big_s1 = _rotr(e, 6) ^ _rotr(e, 11) ^ _rotr(e, 25)
        choose = (e & f) ^ (~e & g)
        temp1 = (h + big_s1 + choose + K[t] + w[t]) & _MASK
        big_s0 = _rotr(a, 2) ^ _rotr(a, 13) ^ _rotr(a, 22)
        majority = (a & b) ^ (a & c) ^ (b & c)
        temp2 = (big_s0 + majority) & _MASK
        h, g, f, e, d, c, b, a = g, f, e, (d + temp1) & _MASK, c, b, a, (temp1 + temp2) & _MASK
    return [(x + y) & _MASK for x, y in zip(state, (a, b, c, d, e, f, g, h), strict=True)]


def padding(message_length: int) -> bytes:
    """Relleno Merkle–Damgård: 0x80, ceros y la longitud en bits (64 bits big-endian)."""
    zeros = (BLOCK_SIZE - (message_length + 9) % BLOCK_SIZE) % BLOCK_SIZE
    return b"\x80" + b"\x00" * zeros + struct.pack(">Q", (message_length * 8) & (2**64 - 1))


class Sha256:
    """Interfaz tipo hashlib. `state`/`length` permiten continuar desde un resumen."""

    def __init__(
        self, data: bytes = b"", *, state: Sequence[int] | None = None, length: int = 0
    ) -> None:
        if state is not None and (len(state) != 8 or length % BLOCK_SIZE):
            raise ValueError("estado inicial inválido: 8 palabras y longitud múltiplo de 64")
        self._state = list(state if state is not None else INITIAL_STATE)
        self._length = length  # bytes ya procesados (incluido el relleno "pegamento")
        self._buffer = b""
        self.update(data)

    def update(self, data: bytes) -> None:
        self._buffer += data
        self._length += len(data)
        while len(self._buffer) >= BLOCK_SIZE:
            self._state = compress(self._state, self._buffer[:BLOCK_SIZE])
            self._buffer = self._buffer[BLOCK_SIZE:]

    def digest(self) -> bytes:
        state = list(self._state)
        tail = self._buffer + padding(self._length)
        for i in range(0, len(tail), BLOCK_SIZE):
            state = compress(state, tail[i : i + BLOCK_SIZE])
        return struct.pack(">8I", *state)

    def hexdigest(self) -> str:
        return self.digest().hex()


def sha256(data: bytes) -> bytes:
    return Sha256(data).digest()


def state_from_digest(digest: bytes) -> tuple[int, ...]:
    """El resumen son los 8 registros finales tal cual: el estado es público."""
    return struct.unpack(">8I", digest)
