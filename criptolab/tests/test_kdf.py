from __future__ import annotations

import unicodedata

import pytest

from criptolab.crypto.kdf import (
    Argon2idParams,
    ScryptParams,
    default_params,
    derive_key,
    encode_password,
)
from criptolab.errors import ParameterError
from tests.conftest import FAST_ARGON2, FAST_SCRYPT


def test_derivation_is_deterministic_and_salt_dependent(fast_kdf):
    a = derive_key(b"clave", b"s" * 16, fast_kdf)
    assert a == derive_key(b"clave", b"s" * 16, fast_kdf)
    assert a != derive_key(b"clave", b"t" * 16, fast_kdf)
    assert a != derive_key(b"Clave", b"s" * 16, fast_kdf)
    assert len(a) == 32


def test_argon2id_and_scrypt_differ():
    assert derive_key(b"x", b"s" * 16, FAST_ARGON2) != derive_key(b"x", b"s" * 16, FAST_SCRYPT)


@pytest.mark.parametrize(
    "params",
    [
        Argon2idParams(memory_kib=4 * 1024 * 1024),  # 4 GiB: ataque de denegación de servicio
        Argon2idParams(iterations=0),
        Argon2idParams(iterations=10_000),
        Argon2idParams(lanes=0),
        Argon2idParams(memory_kib=8, lanes=4),  # por debajo del mínimo de la especificación
        ScryptParams(log2_n=30),
        ScryptParams(r=0),
        ScryptParams(log2_n=20, r=32),  # 4 GiB
    ],
)
def test_hostile_parameters_are_rejected_before_deriving(params):
    with pytest.raises(ParameterError):
        derive_key(b"x", b"s" * 16, params)


def test_short_salt_rejected():
    with pytest.raises(ParameterError):
        derive_key(b"x", b"1234567", FAST_SCRYPT)


def test_password_unicode_normalization():
    composed = "año"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    assert encode_password(composed) == encode_password(decomposed)


def test_default_params_are_strong():
    params = default_params()
    params.validate()
    if isinstance(params, Argon2idParams):
        assert params.memory_kib >= 64 * 1024 and params.iterations >= 3
    else:
        assert params.log2_n >= 17
