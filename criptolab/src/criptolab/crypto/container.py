"""Formato de archivo cifrado `.clab` (versión 1). Especificación: docs/FORMATO.md.

Esquema de claves (inspirado en el diseño de age, sin ser compatible con él):

    clave_archivo   = 32 bytes aleatorios, únicos por archivo
    "estrofas"      = clave_archivo envuelta para cada destinatario:
                        · contraseña → Argon2id/scrypt(contraseña, sal)
                        · X25519     → ECDH efímero + HKDF
    MAC cabecera    = HMAC-SHA256(HKDF(clave_archivo, "cabecera"), cabecera)
    clave_contenido = HKDF(clave_archivo, sal_contenido, "contenido")
    contenido       = STREAM ChaCha20-Poly1305 (crypto/stream.py), AAD = MAC

Ventajas de envolver una clave aleatoria en vez de cifrar directamente con la
derivada de la contraseña: el contenido siempre se cifra con 256 bits de
entropía real, un mismo archivo puede tener varios destinatarios y cambiar de
destinatario no obliga a recifrar el contenido.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import struct
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from criptolab.crypto.kdf import (
    SALT_SIZE,
    Argon2idParams,
    KdfId,
    KdfParams,
    ScryptParams,
    default_params,
    derive_key,
    encode_password,
)
from criptolab.crypto.stream import (
    DEFAULT_CHUNK_SIZE,
    TAG_SIZE,
    decrypt_stream,
    encrypt_stream,
    validate_chunk_size,
)
from criptolab.errors import DecryptionError, FormatError, ParameterError

MAGIC = b"CLAB"
VERSION = 1
FILE_KEY_SIZE = 32
WRAPPED_KEY_SIZE = FILE_KEY_SIZE + TAG_SIZE
PAYLOAD_SALT_SIZE = 16
HEADER_MAC_SIZE = 32
X25519_KEY_SIZE = 32
MAX_RECIPIENTS = 255
EXTENSION = ".clab"

# Separación de dominios: cada uso de HKDF lleva su propia etiqueta, de modo que
# una misma clave de entrada nunca produce la misma salida para dos fines.
_INFO_HEADER = b"criptolab/v1/cabecera"
_INFO_PAYLOAD = b"criptolab/v1/contenido"
_INFO_X25519 = b"criptolab/v1/x25519"
_AAD_PASSWORD = b"criptolab/v1/contrasena"
# Nonce fijo: seguro porque cada clave de envoltura se usa UNA sola vez
# (deriva de una sal o de una clave efímera nuevas en cada cifrado).
_ZERO_NONCE = bytes(12)

_PREFIX = struct.Struct(">4sBBI16sB")  # magic, versión, modo, trozo, sal, nº estrofas
_ARGON2 = struct.Struct(">III")  # memoria KiB, iteraciones, carriles
_SCRYPT = struct.Struct(">BII")  # log2 N, r, p


class Mode(IntEnum):
    PASSWORD = 1
    X25519 = 2


@dataclass(frozen=True, slots=True)
class PasswordStanza:
    params: KdfParams
    salt: bytes
    wrapped_key: bytes


@dataclass(frozen=True, slots=True)
class X25519Stanza:
    ephemeral_public: bytes
    wrapped_key: bytes


Stanza = PasswordStanza | X25519Stanza


@dataclass(frozen=True, slots=True)
class Header:
    mode: Mode
    chunk_size: int
    payload_salt: bytes
    stanzas: tuple[Stanza, ...]
    mac: bytes
    authenticated_bytes: bytes

    @property
    def size(self) -> int:
        return len(self.authenticated_bytes) + len(self.mac)

    def describe(self) -> list[str]:
        lines = [
            f"formato        : CriptoLab v{VERSION}",
            "cifrado        : ChaCha20-Poly1305 (STREAM), HKDF-SHA256, cabecera con HMAC-SHA256",
            f"tamaño de trozo: {self.chunk_size} bytes",
            f"cabecera       : {self.size} bytes",
        ]
        if self.mode is Mode.PASSWORD:
            stanza = self.stanzas[0]
            assert isinstance(stanza, PasswordStanza)
            lines.append("protección     : contraseña")
            lines.append(f"KDF            : {stanza.params.describe()}")
        else:
            lines.append(
                f"protección     : clave pública X25519 ({len(self.stanzas)} destinatarios)"
            )
        lines.append("(la cabecera solo queda autenticada al descifrar)")
        return lines


# ─── Derivaciones ────────────────────────────────────────────────────────────


def _hkdf(ikm: bytes, *, salt: bytes | None, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(ikm)


def _header_mac(file_key: bytes, body: bytes) -> bytes:
    mac_key = _hkdf(file_key, salt=None, info=_INFO_HEADER)
    return hmac.new(mac_key, body, hashlib.sha256).digest()


def _payload_key(file_key: bytes, payload_salt: bytes) -> bytes:
    return _hkdf(file_key, salt=payload_salt, info=_INFO_PAYLOAD)


def _x25519_wrap_key(shared: bytes, ephemeral_public: bytes, recipient_public: bytes) -> bytes:
    # La sal liga la clave de envoltura a ESTE par (efímera, destinatario).
    return _hkdf(shared, salt=ephemeral_public + recipient_public, info=_INFO_X25519)


def _raw_public(key: X25519PublicKey) -> bytes:
    return key.public_bytes_raw()


# ─── Envoltura de la clave de archivo ───────────────────────────────────────


def _wrap_with_password(file_key: bytes, password: str, params: KdfParams) -> PasswordStanza:
    salt = os.urandom(SALT_SIZE)
    wrap_key = derive_key(encode_password(password), salt, params)
    wrapped = ChaCha20Poly1305(wrap_key).encrypt(_ZERO_NONCE, file_key, _AAD_PASSWORD)
    return PasswordStanza(params=params, salt=salt, wrapped_key=wrapped)


def _wrap_for_recipient(file_key: bytes, recipient: X25519PublicKey) -> X25519Stanza:
    ephemeral = X25519PrivateKey.generate()
    ephemeral_public = _raw_public(ephemeral.public_key())
    shared = ephemeral.exchange(recipient)
    wrap_key = _x25519_wrap_key(shared, ephemeral_public, _raw_public(recipient))
    wrapped = ChaCha20Poly1305(wrap_key).encrypt(_ZERO_NONCE, file_key, None)
    return X25519Stanza(ephemeral_public=ephemeral_public, wrapped_key=wrapped)


def _unwrap_with_password(header: Header, password: str) -> bytes:
    stanza = header.stanzas[0]
    assert isinstance(stanza, PasswordStanza)
    # derive_key valida los parámetros ANTES de gastar memoria (anti-DoS).
    wrap_key = derive_key(encode_password(password), stanza.salt, stanza.params)
    try:
        return ChaCha20Poly1305(wrap_key).decrypt(_ZERO_NONCE, stanza.wrapped_key, _AAD_PASSWORD)
    except InvalidTag:
        raise DecryptionError("contraseña incorrecta o archivo manipulado") from None


def _unwrap_with_identities(header: Header, identities: Sequence[X25519PrivateKey]) -> bytes:
    for stanza in header.stanzas:
        assert isinstance(stanza, X25519Stanza)
        ephemeral = X25519PublicKey.from_public_bytes(stanza.ephemeral_public)
        for identity in identities:
            try:
                shared = identity.exchange(ephemeral)
            except ValueError:
                # Punto de orden bajo: el secreto compartido sería todo ceros.
                continue
            wrap_key = _x25519_wrap_key(
                shared, stanza.ephemeral_public, _raw_public(identity.public_key())
            )
            with contextlib.suppress(InvalidTag):
                return ChaCha20Poly1305(wrap_key).decrypt(_ZERO_NONCE, stanza.wrapped_key, None)
    raise DecryptionError("ninguna de las claves privadas puede descifrar este archivo")


# ─── Serialización ──────────────────────────────────────────────────────────


def _serialize_stanza(stanza: Stanza) -> bytes:
    if isinstance(stanza, X25519Stanza):
        return stanza.ephemeral_public + stanza.wrapped_key
    params = stanza.params
    if isinstance(params, Argon2idParams):
        encoded = _ARGON2.pack(params.memory_kib, params.iterations, params.lanes)
    else:
        encoded = _SCRYPT.pack(params.log2_n, params.r, params.p)
    return bytes([params.kdf_id]) + encoded + stanza.salt + stanza.wrapped_key


def _serialize_body(
    mode: Mode, chunk_size: int, payload_salt: bytes, stanzas: Sequence[Stanza]
) -> bytes:
    prefix = _PREFIX.pack(MAGIC, VERSION, mode, chunk_size, payload_salt, len(stanzas))
    return prefix + b"".join(_serialize_stanza(s) for s in stanzas)


def _take(src: BinaryIO, size: int, consumed: list[bytes]) -> bytes:
    data = src.read(size)
    if len(data) != size:
        raise FormatError("cabecera truncada: no es un archivo .clab válido")
    consumed.append(data)
    return data


def _parse_password_stanza(src: BinaryIO, consumed: list[bytes]) -> PasswordStanza:
    kdf_id = _take(src, 1, consumed)[0]
    params: KdfParams
    if kdf_id == KdfId.ARGON2ID:
        memory, iterations, lanes = _ARGON2.unpack(_take(src, _ARGON2.size, consumed))
        params = Argon2idParams(memory_kib=memory, iterations=iterations, lanes=lanes)
    elif kdf_id == KdfId.SCRYPT:
        log2_n, r, p = _SCRYPT.unpack(_take(src, _SCRYPT.size, consumed))
        params = ScryptParams(log2_n=log2_n, r=r, p=p)
    else:
        raise FormatError(f"KDF desconocido ({kdf_id})")
    salt = _take(src, SALT_SIZE, consumed)
    wrapped = _take(src, WRAPPED_KEY_SIZE, consumed)
    return PasswordStanza(params=params, salt=salt, wrapped_key=wrapped)


def parse_header(src: BinaryIO) -> Header:
    """Lee la cabecera y deja `src` posicionado al inicio del contenido cifrado.

    Solo comprueba la ESTRUCTURA. La autenticidad se comprueba en `decrypt`,
    cuando ya se conoce la clave de archivo.
    """
    consumed: list[bytes] = []
    magic, version, mode_byte, chunk_size, payload_salt, count = _PREFIX.unpack(
        _take(src, _PREFIX.size, consumed)
    )
    if magic != MAGIC:
        raise FormatError("no es un archivo .clab (firma mágica incorrecta)")
    if version != VERSION:
        raise FormatError(f"versión de formato no soportada ({version})")
    try:
        mode = Mode(mode_byte)
    except ValueError:
        raise FormatError(f"modo de protección desconocido ({mode_byte})") from None
    try:
        validate_chunk_size(chunk_size)
    except ParameterError as exc:
        raise FormatError(str(exc)) from None

    stanzas: list[Stanza] = []
    if mode is Mode.PASSWORD:
        if count != 1:
            raise FormatError("un archivo con contraseña debe tener exactamente una estrofa")
        stanzas.append(_parse_password_stanza(src, consumed))
    else:
        if count == 0:
            raise FormatError("archivo sin destinatarios")
        for _ in range(count):
            ephemeral = _take(src, X25519_KEY_SIZE, consumed)
            wrapped = _take(src, WRAPPED_KEY_SIZE, consumed)
            stanzas.append(X25519Stanza(ephemeral_public=ephemeral, wrapped_key=wrapped))

    authenticated = b"".join(consumed)
    mac = src.read(HEADER_MAC_SIZE)
    if len(mac) != HEADER_MAC_SIZE:
        raise FormatError("cabecera truncada: falta el MAC")
    return Header(
        mode=mode,
        chunk_size=chunk_size,
        payload_salt=payload_salt,
        stanzas=tuple(stanzas),
        mac=mac,
        authenticated_bytes=authenticated,
    )


# ─── API de flujo ───────────────────────────────────────────────────────────


def encrypt(
    src: BinaryIO,
    dst: BinaryIO,
    *,
    password: str | None = None,
    recipients: Sequence[X25519PublicKey] = (),
    kdf_params: KdfParams | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> Header:
    """Cifra `src` en `dst` con una contraseña O para uno o más destinatarios X25519."""
    if (password is None) == (not recipients):
        raise ParameterError("indica una contraseña o al menos un destinatario (no ambos)")
    if len(recipients) > MAX_RECIPIENTS:
        raise ParameterError(f"como máximo {MAX_RECIPIENTS} destinatarios")
    if password is not None and not password:
        raise ParameterError("la contraseña no puede estar vacía")
    validate_chunk_size(chunk_size)

    file_key = os.urandom(FILE_KEY_SIZE)
    payload_salt = os.urandom(PAYLOAD_SALT_SIZE)
    stanzas: tuple[Stanza, ...]
    if password is not None:
        mode = Mode.PASSWORD
        stanzas = (_wrap_with_password(file_key, password, kdf_params or default_params()),)
    else:
        mode = Mode.X25519
        stanzas = tuple(_wrap_for_recipient(file_key, r) for r in recipients)

    body = _serialize_body(mode, chunk_size, payload_salt, stanzas)
    mac = _header_mac(file_key, body)
    dst.write(body + mac)
    encrypt_stream(_payload_key(file_key, payload_salt), src, dst, aad=mac, chunk_size=chunk_size)
    return Header(mode, chunk_size, payload_salt, stanzas, mac, body)


def decrypt(
    src: BinaryIO,
    dst: BinaryIO,
    *,
    password: str | None = None,
    identities: Sequence[X25519PrivateKey] = (),
) -> Header:
    """Descifra `src` en `dst`. Ver el aviso de `stream.decrypt_stream` sobre `dst`."""
    header = parse_header(src)
    if header.mode is Mode.PASSWORD:
        if password is None:
            raise DecryptionError("este archivo está protegido con contraseña")
        file_key = _unwrap_with_password(header, password)
    else:
        if not identities:
            raise DecryptionError(
                "este archivo está cifrado con clave pública: falta la clave privada"
            )
        file_key = _unwrap_with_identities(header, identities)

    if not hmac.compare_digest(_header_mac(file_key, header.authenticated_bytes), header.mac):
        raise DecryptionError("la cabecera ha sido manipulada")
    decrypt_stream(
        _payload_key(file_key, header.payload_salt),
        src,
        dst,
        aad=header.mac,
        chunk_size=header.chunk_size,
    )
    return header


def inspect(src: BinaryIO) -> Header:
    return parse_header(src)


# ─── API de archivos (escritura atómica) ────────────────────────────────────


@contextlib.contextmanager
def atomic_output(path: Path, *, overwrite: bool = False) -> Iterator[BinaryIO]:
    """Escribe en un temporal del mismo directorio y solo lo renombra si todo va bien.

    Así un descifrado que falla a mitad (datos manipulados) no deja en disco
    texto claro sin verificar, y un cifrado interrumpido no deja un .clab roto.
    El temporal se crea con permisos 0600 (solo el propietario).
    """
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} ya existe (usa --forzar para sobrescribir)")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            yield handle
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _check_distinct(src: Path, dst: Path) -> None:
    if src.resolve() == dst.resolve():
        raise ParameterError("el archivo de salida no puede ser el mismo que el de entrada")


def encrypt_file(
    src: Path,
    dst: Path,
    *,
    password: str | None = None,
    recipients: Sequence[X25519PublicKey] = (),
    kdf_params: KdfParams | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overwrite: bool = False,
) -> Header:
    _check_distinct(src, dst)
    with src.open("rb") as fin, atomic_output(dst, overwrite=overwrite) as fout:
        return encrypt(
            fin,
            fout,
            password=password,
            recipients=recipients,
            kdf_params=kdf_params,
            chunk_size=chunk_size,
        )


def decrypt_file(
    src: Path,
    dst: Path,
    *,
    password: str | None = None,
    identities: Sequence[X25519PrivateKey] = (),
    overwrite: bool = False,
) -> Header:
    _check_distinct(src, dst)
    with src.open("rb") as fin, atomic_output(dst, overwrite=overwrite) as fout:
        return decrypt(fin, fout, password=password, identities=identities)


def default_encrypted_name(path: Path) -> Path:
    return path.with_name(path.name + EXTENSION)


def default_decrypted_name(path: Path) -> Path:
    if path.suffix == EXTENSION:
        return path.with_suffix("")
    return path.with_name(path.name + ".descifrado")
