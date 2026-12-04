"""Generación, almacenamiento y huellas de claves asimétricas.

Una clave, un propósito: X25519 solo para cifrar y Ed25519 solo para firmar.
Reutilizar un mismo par para ambas cosas abre interacciones entre protocolos
que nadie ha analizado.

Formato en disco: PEM estándar (PKCS#8 para la privada, SubjectPublicKeyInfo
para la pública), legible con OpenSSL. La privada se guarda cifrada con
contraseña (PKCS#8 cifrado) salvo que se pida explícitamente lo contrario, y
con permisos 0600 creados de forma atómica (O_EXCL: nunca sigue un enlace
simbólico ni pisa un archivo existente).
"""

from __future__ import annotations

import base64
import hashlib
import os
from enum import Enum
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey

from criptolab.crypto.kdf import encode_password
from criptolab.errors import KeyFileError

PrivateKey = X25519PrivateKey | Ed25519PrivateKey
PublicKey = X25519PublicKey | Ed25519PublicKey

PRIVATE_SUFFIX = ".key"
PUBLIC_SUFFIX = ".pub"


class KeyPurpose(Enum):
    ENCRYPTION = "cifrado"
    SIGNING = "firma"


def generate(purpose: KeyPurpose) -> PrivateKey:
    if purpose is KeyPurpose.ENCRYPTION:
        return X25519PrivateKey.generate()
    return Ed25519PrivateKey.generate()


def purpose_of(key: PrivateKey | PublicKey) -> KeyPurpose:
    if isinstance(key, X25519PrivateKey | X25519PublicKey):
        return KeyPurpose.ENCRYPTION
    return KeyPurpose.SIGNING


def algorithm_name(key: PrivateKey | PublicKey) -> str:
    return "X25519" if purpose_of(key) is KeyPurpose.ENCRYPTION else "Ed25519"


def fingerprint(key: PublicKey) -> str:
    """Huella `SHA256:<base64>` del SubjectPublicKeyInfo (incluye el OID del algoritmo).

    Mismo estilo que OpenSSH. Sirve para comprobar por un canal independiente
    (en persona, por teléfono) que una clave pública es de quien dice ser.
    """
    spki = key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    digest = hashlib.sha256(spki).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _write_new_file(path: Path, data: bytes, mode: int) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, mode)
    except FileExistsError:
        raise KeyFileError(f"{path} ya existe; no se sobrescriben claves") from None
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def save_private_key(key: PrivateKey, path: Path, passphrase: str | None) -> None:
    encryption: serialization.KeySerializationEncryption
    if passphrase:
        encryption = serialization.BestAvailableEncryption(encode_password(passphrase))
    else:
        encryption = serialization.NoEncryption()
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption
    )
    _write_new_file(path, pem, 0o600)


def save_public_key(key: PublicKey, path: Path) -> None:
    pem = key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    _write_new_file(path, pem, 0o644)


def save_keypair(key: PrivateKey, base: Path, passphrase: str | None) -> tuple[Path, Path]:
    """Guarda `<base>.key` y `<base>.pub`. Devuelve ambas rutas."""
    private_path = base.with_name(base.name + PRIVATE_SUFFIX)
    public_path = base.with_name(base.name + PUBLIC_SUFFIX)
    if public_path.exists():
        raise KeyFileError(f"{public_path} ya existe; no se sobrescriben claves")
    save_private_key(key, private_path, passphrase)
    save_public_key(key.public_key(), public_path)
    return private_path, public_path


def load_private_key(path: Path, passphrase: str | None) -> PrivateKey:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise KeyFileError(f"no se pudo leer {path}: {exc.strerror}") from None
    password = encode_password(passphrase) if passphrase else None
    try:
        key = serialization.load_pem_private_key(data, password=password)
    except TypeError:
        # `cryptography` distingue "falta contraseña" / "sobra contraseña".
        if password is None:
            raise KeyFileError(f"{path} está protegida con contraseña") from None
        raise KeyFileError(f"{path} no está cifrada; no indiques contraseña") from None
    except ValueError:
        raise KeyFileError(f"{path}: contraseña incorrecta o clave corrupta") from None
    if not isinstance(key, X25519PrivateKey | Ed25519PrivateKey):
        raise KeyFileError(f"{path}: tipo de clave no soportado (se espera X25519 o Ed25519)")
    return key


def load_public_key(path: Path) -> PublicKey:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise KeyFileError(f"no se pudo leer {path}: {exc.strerror}") from None
    try:
        key = serialization.load_pem_public_key(data)
    except ValueError:
        raise KeyFileError(f"{path}: no es una clave pública PEM válida") from None
    if not isinstance(key, X25519PublicKey | Ed25519PublicKey):
        raise KeyFileError(f"{path}: tipo de clave no soportado (se espera X25519 o Ed25519)")
    return key


def load_encryption_private_key(path: Path, passphrase: str | None) -> X25519PrivateKey:
    key = load_private_key(path, passphrase)
    if not isinstance(key, X25519PrivateKey):
        raise KeyFileError(
            f"{path} es una clave de firma; para descifrar hace falta una de cifrado"
        )
    return key


def load_encryption_public_key(path: Path) -> X25519PublicKey:
    key = load_public_key(path)
    if not isinstance(key, X25519PublicKey):
        raise KeyFileError(f"{path} es una clave de firma; para cifrar hace falta una de cifrado")
    return key


def load_signing_private_key(path: Path, passphrase: str | None) -> Ed25519PrivateKey:
    key = load_private_key(path, passphrase)
    if not isinstance(key, Ed25519PrivateKey):
        raise KeyFileError(f"{path} es una clave de cifrado; para firmar hace falta una de firma")
    return key


def load_signing_public_key(path: Path) -> Ed25519PublicKey:
    key = load_public_key(path)
    if not isinstance(key, Ed25519PublicKey):
        raise KeyFileError(
            f"{path} es una clave de cifrado; para verificar hace falta una de firma"
        )
    return key
