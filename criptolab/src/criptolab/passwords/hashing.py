"""Almacenamiento de contraseñas: hash lento con sal en formato PHC.

Una base de datos de usuarios NUNCA debe guardar contraseñas, ni cifradas ni
con un hash rápido (MD5, SHA-1, SHA-256): si se filtra, un atacante prueba
miles de millones de candidatas por segundo (ver attacks/unsalted_hashes.py).
Lo correcto es un KDF lento y con sal única por usuario, y guardar junto al
resultado todos los parámetros, en el formato estándar PHC:

    $argon2id$v=19$m=65536,t=3,p=4$<sal base64>$<hash base64>
    $scrypt$ln=17,r=8,p=1$<sal base64>$<hash base64>

Guardar los parámetros permite subirlos con el tiempo: `needs_rehash` detecta
hashes antiguos para recalcularlos en el siguiente inicio de sesión correcto.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import os
from dataclasses import dataclass

from criptolab.crypto.kdf import (
    SALT_SIZE,
    Argon2idParams,
    KdfParams,
    ScryptParams,
    default_params,
    derive_key,
    encode_password,
)
from criptolab.errors import FormatError

HASH_SIZE = 32
_ARGON2_VERSION = 19


def _b64encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
    except binascii.Error:
        raise FormatError("hash PHC con base64 inválido") from None


@dataclass(frozen=True, slots=True)
class PasswordHash:
    params: KdfParams
    salt: bytes
    digest: bytes

    def encode(self) -> str:
        salt, digest = _b64encode(self.salt), _b64encode(self.digest)
        p = self.params
        if isinstance(p, Argon2idParams):
            return (
                f"$argon2id$v={_ARGON2_VERSION}$m={p.memory_kib},t={p.iterations},p={p.lanes}"
                f"${salt}${digest}"
            )
        return f"$scrypt$ln={p.log2_n},r={p.r},p={p.p}${salt}${digest}"

    @classmethod
    def parse(cls, encoded: str) -> PasswordHash:
        parts = encoded.split("$")
        try:
            if len(parts) == 6 and parts[0] == "" and parts[1] == "argon2id":
                if parts[2] != f"v={_ARGON2_VERSION}":
                    raise FormatError(f"versión de Argon2 no soportada: {parts[2]}")
                fields = _parse_fields(parts[3], ("m", "t", "p"))
                params: KdfParams = Argon2idParams(
                    memory_kib=fields["m"], iterations=fields["t"], lanes=fields["p"]
                )
                salt, digest = parts[4], parts[5]
            elif len(parts) == 5 and parts[0] == "" and parts[1] == "scrypt":
                fields = _parse_fields(parts[2], ("ln", "r", "p"))
                params = ScryptParams(log2_n=fields["ln"], r=fields["r"], p=fields["p"])
                salt, digest = parts[3], parts[4]
            else:
                raise FormatError("no es un hash PHC de Argon2id o scrypt")
        except ValueError:
            raise FormatError("parámetros PHC mal formados") from None
        decoded_salt, decoded_digest = _b64decode(salt), _b64decode(digest)
        if len(decoded_salt) < 8 or not 16 <= len(decoded_digest) <= 64:
            raise FormatError("sal o hash de longitud inválida")
        return cls(params=params, salt=decoded_salt, digest=decoded_digest)


def _parse_fields(text: str, expected: tuple[str, ...]) -> dict[str, int]:
    fields: dict[str, int] = {}
    for item in text.split(","):
        name, sep, value = item.partition("=")
        if not sep or not value.isdigit():
            raise ValueError(item)
        fields[name] = int(value)
    if tuple(fields) != expected:
        raise ValueError(text)
    return fields


def hash_password(password: str, params: KdfParams | None = None) -> str:
    params = params or default_params()
    salt = os.urandom(SALT_SIZE)
    digest = derive_key(encode_password(password), salt, params, HASH_SIZE)
    return PasswordHash(params=params, salt=salt, digest=digest).encode()


def verify_password(password: str, encoded: str) -> bool:
    """Comprueba en tiempo constante. Los parámetros se validan antes de derivar
    (un hash manipulado en la base de datos no puede pedir 64 GiB de RAM)."""
    stored = PasswordHash.parse(encoded)
    candidate = derive_key(
        encode_password(password), stored.salt, stored.params, len(stored.digest)
    )
    return hmac.compare_digest(candidate, stored.digest)


def needs_rehash(encoded: str, params: KdfParams | None = None) -> bool:
    """True si el hash usa parámetros distintos de los actuales (más débiles u otro KDF)."""
    return PasswordHash.parse(encoded).params != (params or default_params())
