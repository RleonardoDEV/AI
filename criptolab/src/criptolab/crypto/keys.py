"""Generación, almacenamiento y huellas de claves asimétricas.

Una clave, un propósito: X25519 solo para cifrar y Ed25519 solo para firmar.
Reutilizar un mismo par para ambas cosas abre interacciones entre protocolos
que nadie ha analizado.

Formato en disco:

* pública: PEM SubjectPublicKeyInfo estándar, legible con OpenSSL;
* privada sin cifrar: PEM PKCS#8 estándar;
* privada cifrada (lo normal): el DER PKCS#8 dentro de un contenedor `.clab`
  con contraseña (Argon2id + ChaCha20-Poly1305), en un bloque PEM
  `CRIPTOLAB ENCRYPTED PRIVATE KEY`.

¿Por qué no el PKCS#8 cifrado estándar? Porque `cryptography` lo genera con
PBKDF2-HMAC-SHA256 de solo 2.048 iteraciones, sin forma de aumentarlas: quien
robe el archivo podría probar millones de frases de paso por segundo con una
GPU. Argon2id con 64 MiB por intento lo hace órdenes de magnitud más caro
(docs/DISENO.md, D-09). Las claves PKCS#8 cifradas de otras herramientas se
siguen pudiendo leer.

Los archivos se crean con permisos 0600 de forma atómica (O_EXCL: nunca se
sigue un enlace simbólico ni se pisa un archivo existente).
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
from enum import Enum
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey

from criptolab.crypto import container
from criptolab.crypto.kdf import KdfParams, encode_password
from criptolab.errors import DecryptionError, FormatError, KeyFileError, ParameterError

PrivateKey = X25519PrivateKey | Ed25519PrivateKey
PublicKey = X25519PublicKey | Ed25519PublicKey

PRIVATE_SUFFIX = ".key"
PUBLIC_SUFFIX = ".pub"
ENCRYPTED_LABEL = "CRIPTOLAB ENCRYPTED PRIVATE KEY"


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


def _armor(label: str, data: bytes) -> bytes:
    encoded = base64.b64encode(data).decode("ascii")
    lines = "\n".join(encoded[k : k + 64] for k in range(0, len(encoded), 64))
    return f"-----BEGIN {label}-----\n{lines}\n-----END {label}-----\n".encode("ascii")


def _dearmor(label: str, data: bytes) -> bytes | None:
    """Contenido del bloque PEM `label`, o None si el archivo no lo contiene."""
    begin, end = f"-----BEGIN {label}-----".encode(), f"-----END {label}-----".encode()
    start = data.find(begin)
    if start < 0:
        return None
    stop = data.find(end, start)
    if stop < 0:
        raise FormatError("bloque PEM sin línea final")
    body = b"".join(data[start + len(begin) : stop].split())
    try:
        return base64.b64decode(body, validate=True)
    except ValueError:
        raise FormatError("bloque PEM con base64 inválido") from None


def is_encrypted(path: Path) -> bool:
    """True si la clave privada necesita frase de paso (nuestro formato o PKCS#8 cifrado)."""
    try:
        return b"ENCRYPTED PRIVATE KEY-----" in path.read_bytes()
    except OSError as exc:
        raise KeyFileError(f"no se pudo leer {path}: {exc.strerror}") from None


def save_private_key(
    key: PrivateKey, path: Path, passphrase: str | None, kdf_params: KdfParams | None = None
) -> None:
    if passphrase:
        der = key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        sealed = io.BytesIO()
        container.encrypt(io.BytesIO(der), sealed, password=passphrase, kdf_params=kdf_params)
        data = _armor(ENCRYPTED_LABEL, sealed.getvalue())
    else:
        data = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    _write_new_file(path, data, 0o600)


def save_public_key(key: PublicKey, path: Path) -> None:
    pem = key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    _write_new_file(path, pem, 0o644)


def save_keypair(
    key: PrivateKey, base: Path, passphrase: str | None, kdf_params: KdfParams | None = None
) -> tuple[Path, Path]:
    """Guarda `<base>.key` y `<base>.pub`. Devuelve ambas rutas."""
    private_path = base.with_name(base.name + PRIVATE_SUFFIX)
    public_path = base.with_name(base.name + PUBLIC_SUFFIX)
    if public_path.exists():
        raise KeyFileError(f"{public_path} ya existe; no se sobrescriben claves")
    save_private_key(key, private_path, passphrase, kdf_params)
    save_public_key(key.public_key(), public_path)
    return private_path, public_path


def _open_sealed_key(path: Path, sealed: bytes, passphrase: str | None) -> PrivateKey:
    if not passphrase:
        raise KeyFileError(f"{path} está protegida con frase de paso")
    der = io.BytesIO()
    try:
        container.decrypt(io.BytesIO(sealed), der, password=passphrase)
    except DecryptionError:
        raise KeyFileError(f"{path}: frase de paso incorrecta o clave manipulada") from None
    except (FormatError, ParameterError) as exc:
        raise KeyFileError(f"{path}: clave cifrada corrupta ({exc})") from None
    try:
        key = serialization.load_der_private_key(der.getvalue(), password=None)
    except ValueError:
        raise KeyFileError(f"{path}: el contenido descifrado no es una clave PKCS#8") from None
    if not isinstance(key, X25519PrivateKey | Ed25519PrivateKey):
        raise KeyFileError(f"{path}: tipo de clave no soportado (se espera X25519 o Ed25519)")
    return key


def load_private_key(path: Path, passphrase: str | None) -> PrivateKey:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise KeyFileError(f"no se pudo leer {path}: {exc.strerror}") from None
    try:
        sealed = _dearmor(ENCRYPTED_LABEL, data)
    except FormatError as exc:
        raise KeyFileError(f"{path}: {exc}") from None
    if sealed is not None:
        return _open_sealed_key(path, sealed, passphrase)
    password = encode_password(passphrase) if passphrase else None
    try:
        key = serialization.load_pem_private_key(data, password=password)
    except TypeError:
        # `cryptography` distingue "falta contraseña" / "sobra contraseña".
        if password is None:
            raise KeyFileError(f"{path} está protegida con frase de paso") from None
        raise KeyFileError(f"{path} no está cifrada; no indiques frase de paso") from None
    except ValueError:
        raise KeyFileError(f"{path}: frase de paso incorrecta o clave corrupta") from None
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
