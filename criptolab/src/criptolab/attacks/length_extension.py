"""Extensión de longitud contra MAC = SHA-256(secreto || mensaje).

Construir un MAC "a mano" como hash(secreto || mensaje) parece razonable y es
un error clásico (lo tuvo la API de Flickr en 2009). Con SHA-256, SHA-1 o MD5
(construcción Merkle–Damgård), el resumen ES el estado interno tras procesar
`secreto || mensaje || relleno`. Quien conoce el resumen puede seguir
hasheando desde ahí y obtener un MAC válido de

    secreto || mensaje || relleno || extensión_del_atacante

sin conocer el secreto (solo su longitud, que además se puede probar).

Defensa: HMAC, que anida dos hashes con claves derivadas y no es extensible.
SHA-3 y BLAKE2/3 tampoco lo son, pero HMAC es el estándar.
"""

from __future__ import annotations

import hashlib
import hmac
import os

from criptolab.attacks.common import DemoReport
from criptolab.edu.sha256 import Sha256, padding, state_from_digest
from criptolab.errors import AttackError


class NaiveMacServer:
    """Firma peticiones con SHA-256(secreto || mensaje). Vulnerable."""

    def __init__(self, secret: bytes | None = None) -> None:
        self._secret = secret or os.urandom(os.urandom(1)[0] % 32 + 8)

    def sign(self, message: bytes) -> bytes:
        return hashlib.sha256(self._secret + message).digest()

    def verify(self, message: bytes, mac: bytes) -> bool:
        return hmac.compare_digest(self.sign(message), mac)

    @staticmethod
    def parse(message: bytes) -> dict[bytes, bytes]:
        """Como muchos frameworks: si un parámetro se repite, gana el último."""
        params = {}
        for pair in message.split(b"&"):
            name, _, value = pair.partition(b"=")
            params[name] = value
        return params


class HmacServer(NaiveMacServer):
    def sign(self, message: bytes) -> bytes:
        return hmac.new(self._secret, message, hashlib.sha256).digest()


def forge(message: bytes, mac: bytes, extension: bytes, secret_length: int) -> tuple[bytes, bytes]:
    """Devuelve (mensaje_extendido, mac_valido) suponiendo esa longitud de secreto."""
    glue = padding(secret_length + len(message))
    processed = secret_length + len(message) + len(glue)
    hasher = Sha256(state=state_from_digest(mac), length=processed)
    hasher.update(extension)
    return message + glue + extension, hasher.digest()


def attack(
    server: NaiveMacServer, message: bytes, mac: bytes, extension: bytes, max_secret: int = 64
) -> tuple[bytes, bytes, int]:
    """Prueba longitudes de secreto hasta que el servidor acepta la falsificación."""
    for secret_length in range(1, max_secret + 1):
        forged_message, forged_mac = forge(message, mac, extension, secret_length)
        if server.verify(forged_message, forged_mac):
            return forged_message, forged_mac, secret_length
    raise AttackError("ninguna longitud de secreto funcionó (¿el servidor usa HMAC?)")


def demo() -> DemoReport:
    report = DemoReport(
        id="extension-longitud",
        title="Extensión de longitud contra SHA-256(secreto || mensaje)",
        weakness="MAC casero con un hash Merkle–Damgård: el resumen revela el estado interno",
        lesson="usa HMAC-SHA256 (o un AEAD); nunca hash(secreto || datos)",
    )
    server = NaiveMacServer()
    message = b"usuario=ana&rol=lector&caduca=2027-01-01"
    mac = server.sign(message)
    report.log(f"Petición legítima: {message.decode()}")
    report.log(f"MAC observado:     {mac.hex()}")
    forged_message, forged_mac, secret_length = attack(server, message, mac, b"&rol=admin")
    report.log(f"Longitud del secreto deducida probando: {secret_length} bytes")
    report.log(f"Mensaje falsificado: {forged_message!r}")
    report.log(f"MAC falsificado:     {forged_mac.hex()}")
    accepted = server.verify(forged_message, forged_mac)
    role = server.parse(forged_message)[b"rol"].decode()
    report.log(f"¿El servidor lo acepta? {accepted} → rol efectivo: {role!r}")
    secure = HmacServer()
    try:
        attack(secure, message, secure.sign(message), b"&rol=admin")
        immune = False
    except AttackError:
        immune = True
    report.log(f"Mismo ataque contra un servidor con HMAC: {'falla' if immune else '¡funciona!'}")
    report.success = accepted and role == "admin" and immune
    return report
