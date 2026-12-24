"""Contraseñas con Argon2id."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

MIN_LENGTH = 10

_hasher = PasswordHasher()
# Se verifica contra este hash cuando la cuenta no existe, para que la respuesta
# tarde lo mismo y no revele qué correos están registrados.
_DUMMY_HASH = _hasher.hash("contraseña-que-nadie-usa")


def hash_password(password: str) -> str:
    return str(_hasher.hash(password))


def verify_password(password: str, stored: str | None) -> bool:
    try:
        _hasher.verify(stored or _DUMMY_HASH, password)
    except (Argon2Error, InvalidHashError):
        return False
    return stored is not None


def needs_rehash(stored: str) -> bool:
    return bool(_hasher.check_needs_rehash(stored))
