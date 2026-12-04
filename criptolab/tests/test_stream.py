from __future__ import annotations

import io
import os

import pytest

from criptolab.crypto.stream import TAG_SIZE, chunk_nonce, decrypt_stream, encrypt_stream
from criptolab.errors import DecryptionError, ParameterError

KEY = bytes(range(32))
CHUNK = 64


def seal(data: bytes, aad: bytes = b"") -> bytes:
    out = io.BytesIO()
    encrypt_stream(KEY, io.BytesIO(data), out, aad=aad, chunk_size=CHUNK)
    return out.getvalue()


def open_(data: bytes, aad: bytes = b"", key: bytes = KEY) -> bytes:
    out = io.BytesIO()
    decrypt_stream(key, io.BytesIO(data), out, aad=aad, chunk_size=CHUNK)
    return out.getvalue()


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 3 * CHUNK, 5 * CHUNK + 17])
def test_roundtrip_all_boundaries(size):
    data = os.urandom(size)
    sealed = seal(data)
    chunks = max(1, -(-size // CHUNK))
    assert len(sealed) == size + chunks * TAG_SIZE
    assert open_(sealed) == data


def test_nonce_layout():
    assert chunk_nonce(0, False) == bytes(12)
    assert chunk_nonce(1, True) == bytes(10) + b"\x01\x01"
    with pytest.raises(ParameterError):
        chunk_nonce(1 << 88, False)


def test_truncation_at_chunk_boundary_is_detected():
    sealed = seal(os.urandom(3 * CHUNK))
    sealed_chunk = CHUNK + TAG_SIZE
    for keep in (1, 2):
        with pytest.raises(DecryptionError):
            open_(sealed[: keep * sealed_chunk])


def test_truncation_inside_chunk_is_detected():
    sealed = seal(os.urandom(2 * CHUNK + 10))
    with pytest.raises(DecryptionError):
        open_(sealed[:-1])


def test_empty_ciphertext_is_rejected():
    with pytest.raises(DecryptionError):
        open_(b"")


def test_reordering_is_detected():
    sealed = seal(os.urandom(3 * CHUNK))
    n = CHUNK + TAG_SIZE
    c0, c1, c2 = sealed[:n], sealed[n : 2 * n], sealed[2 * n :]
    with pytest.raises(DecryptionError):
        open_(c1 + c0 + c2)


def test_appending_after_final_chunk_is_detected():
    first = seal(os.urandom(CHUNK + 5))
    with pytest.raises(DecryptionError):
        open_(first + first[-(5 + TAG_SIZE) :])


def test_bit_flip_anywhere_is_detected():
    sealed = bytearray(seal(os.urandom(2 * CHUNK + 3)))
    for position in (0, CHUNK, len(sealed) - 1):
        tampered = bytearray(sealed)
        tampered[position] ^= 0x01
        with pytest.raises(DecryptionError):
            open_(bytes(tampered))


def test_wrong_key_and_wrong_aad_fail():
    sealed = seal(b"hola", aad=b"cabecera")
    assert open_(sealed, aad=b"cabecera") == b"hola"
    with pytest.raises(DecryptionError):
        open_(sealed, aad=b"otra")
    with pytest.raises(DecryptionError):
        open_(sealed, aad=b"cabecera", key=bytes(32))
