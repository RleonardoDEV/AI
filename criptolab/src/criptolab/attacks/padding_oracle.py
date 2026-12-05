"""Ataque de oráculo de relleno contra AES-CBC (Vaudenay, 2002).

El servidor descifra AES-CBC y, si el relleno PKCS#7 es incorrecto, responde
algo distinto (un error 500, un mensaje, o simplemente tarda otro tiempo).
Ese único bit de información basta para descifrar CUALQUIER mensaje:

    P[i] = D_k(C[i]) ⊕ C[i-1]

El atacante no conoce D_k(C[i]) (el "valor intermedio"), pero controla
C[i-1]. Prueba 256 valores para el último byte de un C[i-1] falso hasta que
el servidor acepta el relleno: entonces ese byte descifrado vale 0x01, y de
ahí despeja el byte intermedio. Repitiendo con 0x02 0x02, 0x03 0x03 0x03...
recupera el bloque entero con, como mucho, 256 × 16 consultas.

Este ataque (y sus variantes: POODLE, Lucky 13) es la razón por la que TLS
1.3 eliminó CBC: hay que AUTENTICAR antes de descifrar (encrypt-then-MAC o,
mejor, un AEAD) y no dar errores distintos.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from criptolab.attacks.common import (
    BLOCK,
    DemoReport,
    blocks,
    cbc_decrypt,
    cbc_encrypt,
    pkcs7_pad,
    pkcs7_unpad,
    preview,
)
from criptolab.errors import AttackError

Oracle = Callable[[bytes], bool]


class PaddingOracleServer:
    """Servidor vulnerable: revela si el relleno de un mensaje CBC es correcto."""

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or os.urandom(16)
        self.queries = 0

    def encrypt(self, plaintext: bytes) -> bytes:
        iv = os.urandom(BLOCK)
        return iv + cbc_encrypt(self._key, iv, pkcs7_pad(plaintext))

    def padding_is_valid(self, message: bytes) -> bool:
        self.queries += 1
        iv, body = message[:BLOCK], message[BLOCK:]
        try:
            pkcs7_unpad(cbc_decrypt(self._key, iv, body))
        except ValueError:
            return False
        return True


def _decrypt_block(previous: bytes, current: bytes, oracle: Oracle) -> bytes:
    intermediate = bytearray(BLOCK)
    for pad in range(1, BLOCK + 1):
        position = BLOCK - pad
        forged = bytearray(BLOCK)
        for j in range(position + 1, BLOCK):
            forged[j] = intermediate[j] ^ pad  # fuerza los bytes ya conocidos a valer `pad`
        for guess in range(256):
            forged[position] = guess
            if not oracle(bytes(forged) + current):
                continue
            if pad == 1:
                # Falso positivo posible: el descifrado acabó en 0x02 0x02 por azar.
                # Cambiamos el penúltimo byte; si sigue siendo válido, era 0x01 de verdad.
                check = bytearray(forged)
                check[position - 1] ^= 0xFF
                if not oracle(bytes(check) + current):
                    continue
            intermediate[position] = guess ^ pad
            break
        else:
            raise AttackError(f"ningún valor dio relleno válido en la posición {position}")
    return bytes(i ^ p for i, p in zip(intermediate, previous, strict=True))


def padding_oracle_attack(message: bytes, oracle: Oracle) -> bytes:
    """Descifra `IV || C1 || C2 ...` usando solo el oráculo de relleno."""
    if len(message) % BLOCK or len(message) < 2 * BLOCK:
        raise AttackError("mensaje CBC mal formado")
    chunks = blocks(message)
    plaintext = b"".join(
        _decrypt_block(chunks[i - 1], chunks[i], oracle) for i in range(1, len(chunks))
    )
    return pkcs7_unpad(plaintext)


def demo() -> DemoReport:
    report = DemoReport(
        id="oraculo-relleno",
        title="Oráculo de relleno (padding oracle) contra AES-CBC",
        weakness="el servidor descifra CBC sin autenticar y delata si el relleno es válido",
        lesson="usa un AEAD (o encrypt-then-MAC verificado ANTES de descifrar) y errores uniformes",
    )
    server = PaddingOracleServer()
    secret = "IBAN ES91 2100 0418 4502 0005 1332 · saldo: 12.345,67 €".encode()
    message = server.encrypt(secret)
    count = len(message) // BLOCK - 1
    report.log(f"Mensaje interceptado (IV + {count} bloques): {message.hex()[:64]}…")
    report.log("El atacante solo puede enviar mensajes y ver si el servidor responde")
    report.log("'relleno correcto' o 'relleno incorrecto'. No conoce la clave.")
    recovered = padding_oracle_attack(message, server.padding_is_valid)
    report.log(f"Texto recuperado: {preview(recovered)!r}")
    worst = 256 * (len(message) - BLOCK)
    report.log(f"Consultas al servidor: {server.queries} (en el peor caso, {worst})")
    report.success = recovered == secret
    return report
