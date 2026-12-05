"""Piezas comunes del laboratorio: informe de demostración y AES en modos "crudos".

Los modos ECB, CBC y CTR sin autenticación se usan aquí A PROPÓSITO para
construir sistemas vulnerables. El código real debe usar un AEAD
(AES-GCM, ChaCha20-Poly1305), como hace `criptolab.crypto`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

BLOCK = 16


@dataclass(slots=True)
class DemoReport:
    id: str
    title: str
    weakness: str
    lesson: str
    steps: list[str] = field(default_factory=list)
    success: bool = False

    def log(self, line: str = "") -> None:
        self.steps.append(line)

    def render(self) -> str:
        bar = "═" * 78
        outcome = "✔ ATAQUE CON ÉXITO" if self.success else "✘ el ataque no tuvo éxito"
        body = "\n".join(f"  {line}" if line else "" for line in self.steps)
        return (
            f"{bar}\n  {self.title}\n{bar}\n"
            f"  Debilidad: {self.weakness}\n\n{body}\n\n"
            f"  Resultado: {outcome}\n"
            f"  Defensa:   {self.lesson}\n"
        )


def xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b, strict=False))


def blocks(data: bytes, size: int = BLOCK) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data), size)]


def pkcs7_pad(data: bytes, size: int = BLOCK) -> bytes:
    n = size - len(data) % size
    return data + bytes([n]) * n


def pkcs7_unpad(data: bytes, size: int = BLOCK) -> bytes:
    """Lanza ValueError si el relleno es incorrecto (justo lo que explota el oráculo)."""
    if not data or len(data) % size:
        raise ValueError("longitud no múltiplo del bloque")
    n = data[-1]
    if not 1 <= n <= size or data[-n:] != bytes([n]) * n:
        raise ValueError("relleno PKCS#7 incorrecto")
    return data[:-n]


def ecb_encrypt(key: bytes, data: bytes) -> bytes:
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()  # noqa: S305
    return encryptor.update(data) + encryptor.finalize()


def ecb_decrypt(key: bytes, data: bytes) -> bytes:
    decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()  # noqa: S305
    return decryptor.update(data) + decryptor.finalize()


def cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return encryptor.update(data) + encryptor.finalize()


def cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return decryptor.update(data) + decryptor.finalize()


def ctr_keystream_xor(key: bytes, nonce: bytes, data: bytes) -> bytes:
    """AES-CTR: cifrar y descifrar son la misma operación (XOR con el flujo de clave)."""
    encryptor = Cipher(algorithms.AES(key), modes.CTR(nonce)).encryptor()
    return encryptor.update(data) + encryptor.finalize()


def preview(data: bytes, limit: int = 60) -> str:
    text = data.decode("utf-8", errors="replace")
    return text if len(text) <= limit else text[:limit] + "…"
