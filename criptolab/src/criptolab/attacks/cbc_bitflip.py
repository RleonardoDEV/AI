"""Manipulación de bits en AES-CBC: cifrar no es autenticar.

En CBC, P[i] = D_k(C[i]) ⊕ C[i-1]. Si el atacante cambia un bit de C[i-1],
cambia EXACTAMENTE ese bit de P[i] (el bloque i-1 queda destrozado, pero eso
a menudo da igual). Así puede convertir "rol?admin" en "rol;admin" sin
conocer la clave: la confidencialidad no impide la manipulación.
"""

from __future__ import annotations

import os
import urllib.parse

from criptolab.attacks.common import (
    BLOCK,
    DemoReport,
    cbc_decrypt,
    cbc_encrypt,
    pkcs7_pad,
    pkcs7_unpad,
    xor,
)

PREFIX = b"comentario=cocina%20casera;dato="  # 32 bytes: dos bloques exactos
SUFFIX = b";comentario2=%20y%20un%20postre%20casero"
TARGET = b";admin=true;"


class ProfileService:
    """Emite tokens cifrados con datos del usuario y concede permisos según su contenido."""

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or os.urandom(16)

    def issue_token(self, user_data: str) -> bytes:
        # El servicio "escapa" ';' y '=' para que nadie inyecte ";admin=true;".
        quoted = urllib.parse.quote(user_data, safe="").encode()
        iv = os.urandom(BLOCK)
        return iv + cbc_encrypt(self._key, iv, pkcs7_pad(PREFIX + quoted + SUFFIX))

    def decrypt(self, token: bytes) -> bytes:
        return pkcs7_unpad(cbc_decrypt(self._key, token[:BLOCK], token[BLOCK:]))

    def is_admin(self, token: bytes) -> bool:
        return TARGET in self.decrypt(token)


def forge_admin_token(service: ProfileService) -> bytes:
    """Inyecta ';admin=true;' volteando bits, sin conocer la clave."""
    # Bloque de sacrificio (se corromperá) + bloque objetivo con '_' donde irán ';' y '='.
    # '_' no se escapa al codificar como URL, así que conserva su posición exacta.
    sacrificial = "A" * BLOCK
    placeholder = TARGET.replace(b";", b"_").replace(b"=", b"_")
    target_block = placeholder.ljust(BLOCK, b"A")
    token = bytearray(service.issue_token(sacrificial + target_block.decode()))
    # Posición del bloque de sacrificio en el token: IV + bloques del prefijo.
    sacrificial_offset = BLOCK + len(PREFIX)
    wanted = TARGET.ljust(BLOCK, b"A")
    delta = xor(target_block, wanted)
    for i, d in enumerate(delta):
        token[sacrificial_offset + i] ^= d
    return bytes(token)


def demo() -> DemoReport:
    report = DemoReport(
        id="cbc-volteo-bits",
        title="Manipulación de bits en AES-CBC (bit flipping)",
        weakness="los tokens están cifrados pero no autenticados: se pueden modificar a ciegas",
        lesson="cifra con un AEAD: cualquier bit modificado hace fallar la verificación",
    )
    service = ProfileService()
    honest = service.issue_token(";admin=true;")
    report.log("1) Intento ingenuo: pedir un token con los datos ';admin=true;'")
    report.log(f"   El servicio escapa los caracteres → {service.decrypt(honest)[32:60]!r}…")
    report.log(f"   ¿Es administrador? {service.is_admin(honest)}")
    forged = forge_admin_token(service)
    report.log("2) Ataque: se piden los datos 'AAAA…' + '_admin_true_AAAA' y, en el token cifrado,")
    report.log("   se XOR-ea el bloque ANTERIOR con ('_' ⊕ ';') y ('_' ⊕ '=') en esas posiciones.")
    plaintext = service.decrypt(forged)
    sacrificed, injected = plaintext[32:48], plaintext[48:64]
    report.log(f"   Bloque de sacrificio, ahora basura: {sacrificed.hex()}")
    report.log(f"   Bloque siguiente, modificado a voluntad: {injected!r}")
    report.success = service.is_admin(forged)
    report.log(f"   ¿Es administrador? {report.success}")
    return report
