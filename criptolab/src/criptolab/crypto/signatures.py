"""Firmas digitales separadas (Ed25519) para archivos de cualquier tamaño.

Ed25519 "puro" necesita el mensaje entero en memoria, así que se firma un
resumen SHA-512 del archivo precedido de una etiqueta de contexto (como hace
minisign). La etiqueta evita que una firma hecha aquí pueda reinterpretarse
como firma válida de otro protocolo que use la misma clave.

Formato del archivo de firma (texto, una clave por línea):

    criptolab-firma v1
    algoritmo: Ed25519+SHA-512
    clave: SHA256:<huella de la clave pública>
    firma: <base64 de 64 bytes>
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from dataclasses import dataclass
from typing import BinaryIO

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from criptolab.crypto.keys import fingerprint
from criptolab.errors import FormatError, SignatureError

CONTEXT = b"criptolab/v1/firma\x00"
HEADER_LINE = "criptolab-firma v1"
ALGORITHM = "Ed25519+SHA-512"
SIGNATURE_SIZE = 64
SUFFIX = ".firma"
_READ_SIZE = 1024 * 1024


def file_digest(src: BinaryIO) -> bytes:
    digest = hashlib.sha512()
    while block := src.read(_READ_SIZE):
        digest.update(block)
    return digest.digest()


@dataclass(frozen=True, slots=True)
class DetachedSignature:
    signature: bytes
    key_fingerprint: str

    def to_text(self) -> str:
        encoded = base64.b64encode(self.signature).decode("ascii")
        return (
            f"{HEADER_LINE}\nalgoritmo: {ALGORITHM}\n"
            f"clave: {self.key_fingerprint}\nfirma: {encoded}\n"
        )

    @classmethod
    def from_text(cls, text: str) -> DetachedSignature:
        lines = [line.strip() for line in text.strip().splitlines()]
        if len(lines) != 4 or lines[0] != HEADER_LINE:
            raise FormatError("no es un archivo de firma de CriptoLab v1")
        fields: dict[str, str] = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            if not sep:
                raise FormatError(f"línea de firma mal formada: {line!r}")
            fields[name.strip()] = value.strip()
        if fields.get("algoritmo") != ALGORITHM:
            raise FormatError(f"algoritmo de firma no soportado: {fields.get('algoritmo')!r}")
        try:
            signature = base64.b64decode(fields["firma"], validate=True)
            key = fields["clave"]
        except (KeyError, binascii.Error):
            raise FormatError("archivo de firma incompleto o corrupto") from None
        if len(signature) != SIGNATURE_SIZE:
            raise FormatError("la firma no tiene 64 bytes")
        return cls(signature=signature, key_fingerprint=key)


def sign_digest(private_key: Ed25519PrivateKey, digest: bytes) -> DetachedSignature:
    return DetachedSignature(
        signature=private_key.sign(CONTEXT + digest),
        key_fingerprint=fingerprint(private_key.public_key()),
    )


def sign_stream(private_key: Ed25519PrivateKey, src: BinaryIO) -> DetachedSignature:
    return sign_digest(private_key, file_digest(src))


def verify_digest(
    public_key: Ed25519PublicKey, digest: bytes, signature: DetachedSignature
) -> None:
    """Lanza SignatureError si la firma no es válida. No devuelve bool a propósito:
    un `if verify(...)` olvidado no puede convertir una firma falsa en válida."""
    if signature.key_fingerprint != fingerprint(public_key):
        raise SignatureError(
            "la firma se hizo con otra clave "
            f"({signature.key_fingerprint}, no {fingerprint(public_key)})"
        )
    try:
        public_key.verify(signature.signature, CONTEXT + digest)
    except InvalidSignature:
        raise SignatureError(
            "FIRMA NO VÁLIDA: el archivo o la firma han sido modificados"
        ) from None


def verify_stream(
    public_key: Ed25519PublicKey, src: BinaryIO, signature: DetachedSignature
) -> None:
    verify_digest(public_key, file_digest(src), signature)
