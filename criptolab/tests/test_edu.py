from __future__ import annotations

import hashlib
import os
import random

import pytest

from criptolab.edu import numtheory as nt
from criptolab.edu import rsa
from criptolab.edu.sha256 import INITIAL_STATE, K, Sha256, padding, sha256, state_from_digest

# ─── SHA-256 ────────────────────────────────────────────────────────────────


def test_constants_match_fips_180_4():
    assert INITIAL_STATE == (
        0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
        0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19,
    )  # fmt: skip
    assert (K[0], K[1], K[62], K[63]) == (0x428A2F98, 0x71374491, 0xBEF9A3F7, 0xC67178F2)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
        (b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
        (
            b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
        ),
    ],
)
def test_nist_vectors(message, expected):
    assert sha256(message).hex() == expected


def test_matches_hashlib_on_every_padding_boundary():
    for length in range(0, 140):
        data = os.urandom(length)
        assert sha256(data) == hashlib.sha256(data).digest()


def test_incremental_updates():
    h = Sha256()
    for piece in (b"a" * 63, b"b", b"c" * 130):
        h.update(piece)
    assert h.digest() == hashlib.sha256(b"a" * 63 + b"b" + b"c" * 130).digest()


def test_padding_is_merkle_damgard():
    for length in range(0, 130):
        assert (length + len(padding(length))) % 64 == 0
    assert padding(3) == b"\x80" + b"\x00" * 52 + (24).to_bytes(8, "big")


def test_continue_from_state():
    secret_message = b"m" * 40
    glue = padding(len(secret_message))
    resumed = Sha256(state=state_from_digest(sha256(secret_message)), length=64)
    resumed.update(b"extra")
    assert resumed.digest() == hashlib.sha256(secret_message + glue + b"extra").digest()
    with pytest.raises(ValueError):
        Sha256(state=[0] * 8, length=10)


# ─── Teoría de números ──────────────────────────────────────────────────────


def test_egcd_and_modinv():
    g, x, y = nt.egcd(240, 46)
    assert g == 2 and 240 * x + 46 * y == 2
    assert nt.modinv(3, 11) == 4
    with pytest.raises(ValueError):
        nt.modinv(6, 9)


def test_iroot():
    rng = random.Random(7)
    for _ in range(200):
        x, n = rng.randrange(10**80), rng.randint(2, 7)
        root, exact = nt.iroot(x, n)
        assert root**n <= x < (root + 1) ** n
        assert exact == (root**n == x)
    assert nt.iroot(12345**3, 3) == (12345, True)


def test_crt():
    assert nt.crt([2, 3, 2], [3, 5, 7]) == 23  # problema de Sunzi
    with pytest.raises(ValueError):
        nt.crt([1, 2], [4, 6])


def test_primality():
    primes = [p for p in range(2, 500) if all(p % d for d in range(2, int(p**0.5) + 1))]
    assert [n for n in range(500) if nt.is_probable_prime(n)] == primes
    assert not nt.is_probable_prime(561)  # número de Carmichael
    assert nt.is_probable_prime(2**127 - 1)  # primo de Mersenne
    p = nt.random_prime(128)
    assert p.bit_length() == 128 and nt.is_probable_prime(p)


def test_continued_fractions():
    assert nt.continued_fraction(415, 93) == [4, 2, 6, 7]
    assert list(nt.convergents([4, 2, 6, 7])) == [(4, 1), (9, 2), (58, 13), (415, 93)]


def test_fermat_and_common_factor():
    p = nt.next_prime(10**30)
    q = nt.next_prime(p + 10**4)
    assert nt.fermat_factor(p * q) == (p, q)
    r = nt.next_prime(10**25)
    assert nt.common_factor(p * q, p * r) == p
    assert nt.common_factor(p * q, r * nt.next_prime(r)) is None


# ─── RSA de libro ───────────────────────────────────────────────────────────


def test_rsa_roundtrip_and_signature():
    key = rsa.generate(512)
    assert key.n.bit_length() == 512
    m = rsa.to_int(b"Hola, RSA")
    assert key.decrypt(key.public.encrypt(m)) == m
    assert rsa.to_bytes(key.decrypt(key.public.encrypt(m))) == b"Hola, RSA"
    assert key.public.verify(m, key.sign(m))
    assert not key.public.verify(m + 1, key.sign(m))


def test_rsa_rejects_bad_parameters():
    with pytest.raises(ValueError):
        rsa.from_primes(11, 11)
    with pytest.raises(ValueError):
        rsa.from_primes(7, 13, e=3)  # gcd(3, 72) = 3
    with pytest.raises(ValueError):
        rsa.generate(512).public.encrypt(-1)
