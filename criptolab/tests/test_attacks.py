from __future__ import annotations

import hashlib
import hmac
import os
import random
import secrets

import pytest

from criptolab.attacks import (
    cbc_bitflip,
    ecb,
    length_extension,
    mersenne,
    nonce_reuse,
    padding_oracle,
    registry,
    rsa_attacks,
    timing,
    unsalted_hashes,
)
from criptolab.attacks.common import (
    BLOCK,
    blocks,
    cbc_encrypt,
    ctr_keystream_xor,
    ecb_encrypt,
    pkcs7_pad,
    pkcs7_unpad,
    xor,
)
from criptolab.edu import numtheory as nt
from criptolab.edu import rsa
from criptolab.errors import AttackError, ParameterError

# ─── Piezas comunes ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("length", range(0, 40))
def test_pkcs7_roundtrip(length):
    data = os.urandom(length)
    padded = pkcs7_pad(data)
    assert len(padded) % BLOCK == 0 and len(padded) > len(data)
    assert pkcs7_unpad(padded) == data


@pytest.mark.parametrize("bad", [b"", b"A" * 15, b"A" * 15 + b"\x00", b"A" * 14 + b"\x01\x02"])
def test_pkcs7_rejects_bad_padding(bad):
    with pytest.raises(ValueError, match="relleno|longitud"):
        pkcs7_unpad(bad)


def test_xor_and_blocks():
    assert xor(b"\x0f\xf0", b"\xff\xff") == b"\xf0\x0f"
    assert blocks(b"a" * 20) == [b"a" * 16, b"a" * 4]


# ─── ECB ────────────────────────────────────────────────────────────────────


def test_ecb_reveals_image_shape_and_cbc_does_not():
    key, image = os.urandom(16), ecb.image_to_bytes(ecb.PADLOCK)
    ecb_rows = ecb.render_blocks(ecb_encrypt(key, image), 16)
    # Con ECB, un símbolo por color: el dibujo se conserva exactamente.
    assert len(set("".join(ecb_rows))) == 2
    background = ecb_rows[0][0]
    for original, row in zip(ecb.PADLOCK, ecb_rows, strict=True):
        assert [c == "." for c in original] == [c == background for c in row]
    assert ecb.has_repeated_blocks(ecb_encrypt(key, image))
    assert not ecb.has_repeated_blocks(cbc_encrypt(key, os.urandom(16), image))


@pytest.mark.parametrize("secret", [b"x", b"exactamente16 by", "Ñandú: 1234 €; ok".encode() * 2])
def test_byte_at_a_time_recovers_secret(secret):
    oracle = ecb.EcbOracle(secret)
    assert ecb.detect_block_size(oracle) == (16, len(secret))
    assert ecb.byte_at_a_time(oracle) == secret


# ─── Oráculo de relleno ─────────────────────────────────────────────────────


@pytest.mark.parametrize("length", [0, 1, 15, 16, 17, 40])
def test_padding_oracle_decrypts_without_key(length):
    server = padding_oracle.PaddingOracleServer()
    secret = os.urandom(length)
    message = server.encrypt(secret)
    assert padding_oracle.padding_oracle_attack(message, server.padding_is_valid) == secret
    # 256 candidatos por byte como mucho, más ≤2 comprobaciones de falso positivo por bloque.
    assert server.queries <= 256 * (len(message) - BLOCK) + 2 * (len(message) // BLOCK)


def test_padding_oracle_rejects_malformed_message():
    server = padding_oracle.PaddingOracleServer()
    with pytest.raises(AttackError):
        padding_oracle.padding_oracle_attack(b"corto", server.padding_is_valid)


# ─── CBC bit flipping ───────────────────────────────────────────────────────


def test_cbc_bitflip_forges_admin_token():
    service = cbc_bitflip.ProfileService()
    assert not service.is_admin(service.issue_token(";admin=true;"))
    forged = cbc_bitflip.forge_admin_token(service)
    assert service.is_admin(forged)


# ─── Reutilización de nonce ─────────────────────────────────────────────────


def test_nonce_reuse_known_plaintext_is_exact():
    key, nonce = os.urandom(16), os.urandom(16)
    p1, p2 = b"transferir 100 EUR a Ana", b"transferir 999 EUR a Eva"
    c1, c2 = ctr_keystream_xor(key, nonce, p1), ctr_keystream_xor(key, nonce, p2)
    assert nonce_reuse.recover_with_known_plaintext(c1, c2, p1) == p2


def test_nonce_reuse_statistical_attack_recovers_most_text():
    key, nonce = os.urandom(16), os.urandom(16)
    plaintexts = [p.encode() for p in nonce_reuse.PROVERBS]
    ciphertexts = [ctr_keystream_xor(key, nonce, p) for p in plaintexts]
    keystream = nonce_reuse.break_fixed_nonce(ciphertexts)
    recovered = [xor(c, keystream) for c in ciphertexts]
    # Las columnas iniciales tienen 25 muestras: deben salir perfectas.
    assert all(r[:20] == p[:20] for r, p in zip(recovered, plaintexts, strict=True))
    pairs = zip(b"".join(plaintexts), b"".join(recovered), strict=True)
    correct = sum(a == b for a, b in pairs)
    assert correct / sum(map(len, plaintexts)) > 0.9


# ─── Extensión de longitud ──────────────────────────────────────────────────


@pytest.mark.parametrize("secret_length", [1, 8, 55, 56, 64, 100])
def test_length_extension_forgery_is_valid(secret_length):
    secret = os.urandom(secret_length)
    message, extension = b"usuario=ana&rol=lector", b"&rol=admin"
    mac = hashlib.sha256(secret + message).digest()
    forged_message, forged_mac = length_extension.forge(message, mac, extension, secret_length)
    assert forged_message.startswith(message) and forged_message.endswith(extension)
    assert hashlib.sha256(secret + forged_message).digest() == forged_mac


def test_length_extension_attack_guesses_secret_length_and_fails_against_hmac():
    server = length_extension.NaiveMacServer(secret=b"s" * 21)
    message = b"usuario=ana&rol=lector"
    forged, mac, length = length_extension.attack(server, message, server.sign(message), b"&rol=x")
    assert length == 21 and server.verify(forged, mac)
    assert server.parse(forged)[b"rol"] == b"x"
    secure = length_extension.HmacServer(secret=b"s" * 21)
    assert secure.sign(message) == hmac.new(b"s" * 21, message, hashlib.sha256).digest()
    with pytest.raises(AttackError):
        length_extension.attack(secure, message, secure.sign(message), b"&rol=x", max_secret=32)


# ─── Temporización ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("seed", range(5))
def test_timing_attack_recovers_token_from_leaky_comparison(seed):
    rng = random.Random(seed)
    token = bytes(rng.choice(timing.HEX) for _ in range(8))
    verifier = timing.LeakyVerifier(token, rng)
    assert timing.timing_attack(verifier, len(token)) == token


def test_timing_attack_fails_against_constant_time_comparison():
    rng = random.Random(1)
    token = bytes(rng.choice(timing.HEX) for _ in range(8))
    verifier = timing.LeakyVerifier(token, rng, constant_time=True)
    assert timing.timing_attack(verifier, len(token)) != token


# ─── Mersenne Twister ───────────────────────────────────────────────────────


def test_untemper_inverts_temper():
    for value in [0, 1, 0xFFFFFFFF, *(secrets.randbits(32) for _ in range(1000))]:
        assert mersenne.untemper(mersenne.temper(value)) == value


def test_clone_predicts_future_outputs():
    victim = random.Random(secrets.randbits(64))
    for _ in range(secrets.randbelow(1000)):  # posición arbitraria en la secuencia
        victim.random()
    observed = [victim.getrandbits(32) for _ in range(mersenne.STATE_WORDS)]
    cloned = mersenne.clone(observed)
    assert [cloned.getrandbits(32) for _ in range(2000)] == [
        victim.getrandbits(32) for _ in range(2000)
    ]
    assert cloned.random() == victim.random()


def test_clone_needs_624_outputs():
    with pytest.raises(AttackError):
        mersenne.clone([1, 2, 3])


# ─── RSA ────────────────────────────────────────────────────────────────────


def test_small_exponent_attack():
    key = rsa.generate(512, e=3)
    m = rsa.to_int(b"hola")
    assert rsa_attacks.small_exponent_attack(key.public.encrypt(m), 3) == m
    big = key.n - 12345  # m³ > n: el cifrado da la vuelta y la raíz ya no es exacta
    with pytest.raises(AttackError):
        rsa_attacks.small_exponent_attack(key.public.encrypt(big), 3)


def test_hastad_broadcast():
    keys = [rsa.generate(512, e=3) for _ in range(3)]
    m = rsa.to_int(b"el mismo mensaje para los tres")
    ciphertexts = [k.public.encrypt(m) for k in keys]
    assert rsa_attacks.hastad_broadcast(ciphertexts, [k.n for k in keys], 3) == m
    with pytest.raises(AttackError):
        rsa_attacks.hastad_broadcast(ciphertexts[:2], [k.n for k in keys[:2]], 3)


def test_common_modulus_attack():
    key = rsa.generate(512)
    phi = (key.p - 1) * (key.q - 1)
    e2 = next(e for e in range(3, 1000, 2) if nt.egcd(e, phi)[0] == 1 and e != 65537)
    m = rsa.to_int(b"modulo compartido")
    c1, c2 = pow(m, 65537, key.n), pow(m, e2, key.n)
    assert rsa_attacks.common_modulus_attack(key.n, 65537, c1, e2, c2) == m
    with pytest.raises(AttackError):
        rsa_attacks.common_modulus_attack(key.n, 6, c1, 9, c2)


def test_wiener_attack_recovers_small_d_only():
    weak = rsa_attacks.wiener_vulnerable_key(512)
    assert rsa_attacks.wiener_attack(weak.e, weak.n) == weak.d
    normal = rsa.generate(512)
    with pytest.raises(AttackError):
        rsa_attacks.wiener_attack(normal.e, normal.n)


def test_fermat_and_shared_prime_factorization():
    p = nt.random_prime(256)
    q = nt.next_prime(p + 1000)
    assert nt.fermat_factor(p * q) == (p, q)
    shared = nt.random_prime(256)
    n1, n2 = shared * nt.random_prime(256), shared * nt.random_prime(256)
    assert nt.common_factor(n1, n2) == shared


# ─── Hashes sin sal ─────────────────────────────────────────────────────────


def test_unsalted_database_leaks_equal_passwords():
    leaked = unsalted_hashes.leaked_database()
    assert leaked["ana"] == leaked["marta"]
    assert len(set(leaked.values())) == len(leaked) - 1


def test_dictionary_attack_cracks_weak_passwords_only():
    cracked = unsalted_hashes.dictionary_attack(
        unsalted_hashes.leaked_database(), ["dragon", "123456", "tequiero", "barcelona"]
    )
    assert cracked == {
        "ana": "123456",
        "marta": "123456",
        "luis": "tequiero",
        "sofia": "dragon",
        "pablo": "Barcelona2024",
    }


def test_candidates_apply_common_rules():
    produced = set(unsalted_hashes.candidates(["sol"]))
    assert {"sol", "Sol", "sol1990", "Sol2026"} <= produced


# ─── Catálogo y demostraciones ──────────────────────────────────────────────


@pytest.mark.parametrize("demo_id", list(registry.DEMOS))
def test_every_demo_succeeds(demo_id):
    report = registry.run(demo_id)
    assert report.id == demo_id
    assert report.success, report.render()
    rendered = report.render()
    assert report.title in rendered and "✔" in rendered and report.lesson in rendered


def test_unknown_demo():
    with pytest.raises(ParameterError, match="disponibles"):
        registry.run("no-existe")
