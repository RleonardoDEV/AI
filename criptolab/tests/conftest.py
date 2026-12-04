from __future__ import annotations

import pytest

from criptolab.crypto.kdf import Argon2idParams, KdfParams, ScryptParams, argon2_available

# Parámetros deliberadamente baratos para que la suite sea rápida. NUNCA se usan
# fuera de los tests: la CLI siempre usa los valores por defecto (RFC 9106).
FAST_ARGON2 = Argon2idParams(memory_kib=64, iterations=1, lanes=1)
FAST_SCRYPT = ScryptParams(log2_n=4, r=1, p=1)


@pytest.fixture(params=["argon2id", "scrypt"])
def fast_kdf(request: pytest.FixtureRequest) -> KdfParams:
    if request.param == "argon2id":
        if not argon2_available():
            pytest.skip("el backend de OpenSSL no soporta Argon2id")
        return FAST_ARGON2
    return FAST_SCRYPT
