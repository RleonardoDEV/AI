from __future__ import annotations

import io
import os
import struct
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from criptolab.crypto import container
from criptolab.crypto.container import Mode, X25519Stanza
from criptolab.crypto.kdf import Argon2idParams, ScryptParams
from criptolab.errors import DecryptionError, FormatError, ParameterError
from tests.conftest import FAST_SCRYPT

CHUNK = 64


def encrypt_bytes(data: bytes, **kwargs) -> bytes:
    out = io.BytesIO()
    container.encrypt(io.BytesIO(data), out, chunk_size=CHUNK, **kwargs)
    return out.getvalue()


def decrypt_bytes(blob: bytes, **kwargs) -> bytes:
    out = io.BytesIO()
    container.decrypt(io.BytesIO(blob), out, **kwargs)
    return out.getvalue()


# ─── Contraseña ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("size", [0, 10, CHUNK, 5 * CHUNK + 3])
def test_password_roundtrip(fast_kdf, size):
    data = os.urandom(size)
    blob = encrypt_bytes(data, password="correcto caballo batería grapa", kdf_params=fast_kdf)
    assert blob.startswith(b"CLAB\x01\x01")
    assert decrypt_bytes(blob, password="correcto caballo batería grapa") == data


def test_wrong_password_fails(fast_kdf):
    blob = encrypt_bytes(b"secreto", password="buena", kdf_params=fast_kdf)
    with pytest.raises(DecryptionError):
        decrypt_bytes(blob, password="mala")


def test_same_input_produces_different_ciphertexts():
    a = encrypt_bytes(b"igual", password="pw", kdf_params=FAST_SCRYPT)
    b = encrypt_bytes(b"igual", password="pw", kdf_params=FAST_SCRYPT)
    assert a != b  # sal, clave de archivo y sal de contenido aleatorias


def test_every_single_byte_flip_is_detected():
    blob = encrypt_bytes(b"x" * (2 * CHUNK + 5), password="pw", kdf_params=FAST_SCRYPT)
    for position in range(len(blob)):
        tampered = bytearray(blob)
        tampered[position] ^= 0x80
        with pytest.raises((DecryptionError, FormatError, ParameterError)):
            decrypt_bytes(bytes(tampered), password="pw")


def test_truncated_payload_is_detected():
    blob = encrypt_bytes(b"y" * (3 * CHUNK), password="pw", kdf_params=FAST_SCRYPT)
    header = container.parse_header(io.BytesIO(blob))
    body = blob[header.size :]
    for cut in (0, CHUNK + 16, 2 * (CHUNK + 16), len(body) - 1):
        with pytest.raises(DecryptionError):
            decrypt_bytes(blob[: header.size + cut], password="pw")


def test_hostile_kdf_parameters_are_rejected_before_any_work():
    # Un atacante reescribe la memoria de Argon2id a 4 GiB: debe fallar al instante,
    # no intentar reservar la memoria.
    blob = bytearray(
        encrypt_bytes(
            b"z", password="pw", kdf_params=Argon2idParams(memory_kib=64, iterations=1, lanes=1)
        )
    )
    offset = struct.calcsize(">4sBBI16sB") + 1  # tras el prefijo y el id de KDF
    blob[offset : offset + 4] = (4 * 1024 * 1024).to_bytes(4, "big")
    with pytest.raises(ParameterError):
        decrypt_bytes(bytes(blob), password="pw")


def test_password_file_needs_password():
    blob = encrypt_bytes(b"z", password="pw", kdf_params=FAST_SCRYPT)
    with pytest.raises(DecryptionError, match="contraseña"):
        decrypt_bytes(blob)


def test_inspect_does_not_need_secrets():
    blob = encrypt_bytes(b"z", password="pw", kdf_params=ScryptParams(log2_n=5, r=2, p=1))
    header = container.inspect(io.BytesIO(blob))
    assert header.mode is Mode.PASSWORD
    assert header.chunk_size == CHUNK
    assert any("scrypt (N=2^5, r=2, p=1)" in line for line in header.describe())


@pytest.mark.parametrize(
    "blob",
    [
        b"",
        b"NOPE" + bytes(60),
        b"CLAB\x02" + bytes(60),
        b"CLAB\x01\x07" + bytes(60),
        b"CLAB\x01\x01",
    ],
)
def test_malformed_headers(blob):
    with pytest.raises(FormatError):
        container.parse_header(io.BytesIO(blob))


# ─── Clave pública ──────────────────────────────────────────────────────────


def test_multi_recipient_roundtrip():
    alice, bob, eve = (X25519PrivateKey.generate() for _ in range(3))
    data = os.urandom(3 * CHUNK + 1)
    blob = encrypt_bytes(data, recipients=[alice.public_key(), bob.public_key()])
    assert decrypt_bytes(blob, identities=[alice]) == data
    assert decrypt_bytes(blob, identities=[bob]) == data
    assert decrypt_bytes(blob, identities=[eve, bob]) == data
    with pytest.raises(DecryptionError):
        decrypt_bytes(blob, identities=[eve])
    header = container.inspect(io.BytesIO(blob))
    assert header.mode is Mode.X25519 and len(header.stanzas) == 2


def test_adding_a_recipient_breaks_the_header_mac():
    alice = X25519PrivateKey.generate()
    blob = encrypt_bytes(b"datos", recipients=[alice.public_key()])
    header = container.parse_header(io.BytesIO(blob))
    stanza = header.stanzas[0]
    assert isinstance(stanza, X25519Stanza)
    # Duplicamos la estrofa y ajustamos el contador: la estructura es válida,
    # pero el MAC de la cabecera ya no cuadra.
    body = bytearray(header.authenticated_bytes)
    body[26] = 2
    forged = (
        bytes(body)
        + stanza.ephemeral_public
        + stanza.wrapped_key
        + blob[len(header.authenticated_bytes) :]
    )
    with pytest.raises(DecryptionError, match="cabecera"):
        decrypt_bytes(forged, identities=[alice])


def test_low_order_ephemeral_key_is_handled():
    alice = X25519PrivateKey.generate()
    blob = bytearray(encrypt_bytes(b"datos", recipients=[alice.public_key()]))
    start = struct.calcsize(">4sBBI16sB")
    blob[start : start + 32] = bytes(32)  # punto de orden bajo
    with pytest.raises(DecryptionError):
        decrypt_bytes(bytes(blob), identities=[alice])


def test_api_misuse_is_rejected():
    alice = X25519PrivateKey.generate()
    with pytest.raises(ParameterError):
        encrypt_bytes(b"x")
    with pytest.raises(ParameterError):
        encrypt_bytes(b"x", password="pw", recipients=[alice.public_key()])
    with pytest.raises(ParameterError):
        encrypt_bytes(b"x", password="")


# ─── Archivos ───────────────────────────────────────────────────────────────


def test_file_roundtrip_and_permissions(tmp_path):
    src = tmp_path / "informe.txt"
    src.write_bytes(b"contenido confidencial\n" * 100)
    enc = container.default_encrypted_name(src)
    container.encrypt_file(src, enc, password="pw", kdf_params=FAST_SCRYPT)
    dec = tmp_path / "recuperado.txt"
    container.decrypt_file(enc, dec, password="pw")
    assert dec.read_bytes() == src.read_bytes()
    if os.name == "posix":
        assert dec.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        container.decrypt_file(enc, dec, password="pw")


def test_failed_decryption_leaves_no_plaintext(tmp_path):
    src = tmp_path / "a.txt"
    src.write_bytes(b"A" * 1000)
    enc = tmp_path / "a.txt.clab"
    container.encrypt_file(src, enc, password="pw", kdf_params=FAST_SCRYPT, chunk_size=CHUNK)
    blob = bytearray(enc.read_bytes())
    blob[-1] ^= 1  # se corrompe el ÚLTIMO trozo: los anteriores sí se verifican
    enc.write_bytes(bytes(blob))
    out = tmp_path / "salida.txt"
    with pytest.raises(DecryptionError):
        container.decrypt_file(enc, out, password="pw")
    assert not out.exists()
    assert set(tmp_path.iterdir()) == {src, enc}  # ni salida ni temporales


def test_refuses_to_overwrite_input(tmp_path):
    src = tmp_path / "a.txt"
    src.write_bytes(b"x")
    with pytest.raises(ParameterError):
        container.encrypt_file(src, src, password="pw", kdf_params=FAST_SCRYPT, overwrite=True)


def test_default_names():
    assert container.default_encrypted_name(Path("a/b.txt")) == Path("a/b.txt.clab")
    assert container.default_decrypted_name(Path("a/b.txt.clab")) == Path("a/b.txt")
    assert container.default_decrypted_name(Path("a/b.bin")) == Path("a/b.bin.descifrado")
