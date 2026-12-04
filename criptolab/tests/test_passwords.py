from __future__ import annotations

import math
import re
import string

import pytest
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from criptolab.crypto.kdf import Argon2idParams, argon2_available
from criptolab.errors import FormatError, ParameterError
from criptolab.passwords import breaches, generator, hashing, strength
from criptolab.passwords.resources_loader import common_passwords, spanish_words
from tests.conftest import FAST_ARGON2, FAST_SCRYPT

# ─── Hash de contraseñas (PHC) ─────────────────────────────────────────────


def test_hash_and_verify(fast_kdf):
    encoded = hashing.hash_password("correcta", fast_kdf)
    assert hashing.verify_password("correcta", encoded)
    assert not hashing.verify_password("incorrecta", encoded)
    assert hashing.hash_password("correcta", fast_kdf) != encoded  # sal única


def test_phc_formats():
    assert re.fullmatch(
        r"\$argon2id\$v=19\$m=64,t=1,p=1\$[A-Za-z0-9+/]{22}\$[A-Za-z0-9+/]{43}",
        hashing.hash_password("x", FAST_ARGON2),
    )
    assert re.fullmatch(
        r"\$scrypt\$ln=4,r=1,p=1\$[A-Za-z0-9+/]{22}\$[A-Za-z0-9+/]{43}",
        hashing.hash_password("x", FAST_SCRYPT),
    )


@pytest.mark.skipif(not argon2_available(), reason="backend sin Argon2id")
def test_interoperates_with_reference_phc_encoding():
    """Nuestro formato es el estándar: lo verifica la implementación de `cryptography`."""
    if not hasattr(Argon2id, "verify_phc_encoded"):
        pytest.skip("cryptography demasiado antigua para PHC")
    encoded = hashing.hash_password("interoperable", FAST_ARGON2)
    Argon2id.verify_phc_encoded(b"interoperable", encoded)
    reference = Argon2id(salt=b"s" * 16, length=32, iterations=1, lanes=1, memory_cost=64)
    assert hashing.verify_password("abc", reference.derive_phc_encoded(b"abc"))


def test_needs_rehash():
    old = hashing.hash_password("x", FAST_SCRYPT)
    assert hashing.needs_rehash(old, Argon2idParams())
    assert not hashing.needs_rehash(old, FAST_SCRYPT)


@pytest.mark.parametrize(
    "encoded",
    [
        "",
        "$md5$abc",
        "$argon2id$v=16$m=64,t=1,p=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA",
        "$argon2id$v=19$t=1,m=64,p=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA",
        "$argon2id$v=19$m=64,t=1,p=1$!!$aGFzaGhhc2hoYXNoaGFzaA",
        "$scrypt$ln=4,r=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA",
    ],
)
def test_malformed_phc(encoded):
    with pytest.raises(FormatError):
        hashing.verify_password("x", encoded)


def test_hostile_phc_parameters_rejected():
    hostile = "$argon2id$v=19$m=4294967295,t=1,p=1$c2FsdHNhbHRzYWx0$aGFzaGhhc2hoYXNoaGFzaA"
    with pytest.raises(ParameterError):
        hashing.verify_password("x", hostile)


# ─── Generador ──────────────────────────────────────────────────────────────


def test_inclusion_exclusion_by_brute_force():
    import itertools

    alphabet = {"a": 0, "b": 0, "X": 1, "7": 2}
    for length in range(1, 6):
        brute = sum(
            1
            for s in itertools.product(alphabet, repeat=length)
            if {alphabet[c] for c in s} == {0, 1, 2}
        )
        assert generator.count_strings_with_all_classes(length, [2, 1, 1]) == brute


def test_password_contains_every_class_and_reports_entropy():
    for _ in range(50):
        secret = generator.generate_password(8)
        value = secret.value
        assert len(value) == 8
        assert any(c in string.ascii_lowercase for c in value)
        assert any(c in string.ascii_uppercase for c in value)
        assert any(c in string.digits for c in value)
        assert any(c in generator.SYMBOLS for c in value)
    full = generator.generate_password(20)
    assert 125 < full.entropy_bits < 20 * math.log2(90)
    assert "value" not in repr(full)  # el secreto no se cuela en logs


def test_password_options():
    secret = generator.generate_password(64, symbols=False, exclude_ambiguous=True)
    assert not set(secret.value) & generator.AMBIGUOUS
    assert not set(secret.value) & set(generator.SYMBOLS)
    digits_only = generator.generate_password(6, lowercase=False, uppercase=False, symbols=False)
    assert digits_only.value.isdigit()
    assert digits_only.entropy_bits == pytest.approx(6 * math.log2(10))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"length": 2},
        {"length": 5000},
        {"length": 8, "lowercase": False, "uppercase": False, "digits": False, "symbols": False},
    ],
)
def test_password_invalid_options(kwargs):
    with pytest.raises(ParameterError):
        generator.generate_password(**kwargs)


def test_passphrase():
    secret = generator.generate_passphrase(7)
    words = secret.value.split("-")
    assert len(words) == 7 and all(w in spanish_words() for w in words)
    assert secret.entropy_bits == pytest.approx(7 * math.log2(len(spanish_words())))
    capital = generator.generate_passphrase(3, separator=" ", capitalize=True)
    assert all(w[0].isupper() for w in capital.value.split(" "))
    with pytest.raises(ParameterError):
        generator.generate_passphrase(4, wordlist=["a", "b", "a"])


def test_wordlists_are_clean():
    words = spanish_words()
    assert len(words) == len(set(words)) > 1000
    assert all(re.fullmatch(r"[a-z]{3,11}", w) for w in words)
    ranks = common_passwords()
    assert ranks["123456"] == 1 and ranks["password"] == 2


# ─── Estimador de fortaleza ─────────────────────────────────────────────────

YEAR = 2026


@pytest.mark.parametrize(
    "password",
    ["123456", "password", "P@ssw0rd", "tequiero", "qwerty123", "aaaaaaaa", "abcdefgh", "drowssap"],
)
def test_terrible_passwords_score_zero(password):
    assert strength.estimate(password, reference_year=YEAR).score == 0


@pytest.mark.parametrize(
    ("password", "max_score"),
    [
        ("Contraseña2024", 1),
        ("asdfghjklñ", 1),
        ("01011990", 1),
        ("12/05/1987", 1),
        ("elefanteazul", 2),
    ],
)
def test_weak_passwords(password, max_score):
    assert strength.estimate(password, reference_year=YEAR).score <= max_score


@pytest.mark.parametrize(
    "password", ["Kx9#mQ2$vL7!pW4^", "templo-espada-llegar-noche-cola-pelota-gracioso"]
)
def test_strong_passwords(password):
    report = strength.estimate(password, reference_year=YEAR)
    assert report.score == 4
    assert report.crack_times[-1].seconds > 3600  # incluso con hash rápido


def test_each_pattern_is_detected():
    def patterns(pw: str) -> set[str]:
        return {m.pattern for m in strength.estimate(pw, reference_year=YEAR).sequence}

    assert strength.SEQUENCE in patterns("xq7Zabcdefw")
    assert strength.REPEAT in patterns("x7Q#zzzzzzzz")
    assert strength.KEYBOARD in patterns("7Q#asdfghj")
    assert strength.DATE in patterns("Qz#14031999")
    assert strength.YEAR in patterns("Qz#Kp1987")
    assert strength.DICTIONARY in patterns("Qz#7caballo")


def test_l33t_reversed_and_uppercase_feedback():
    report = strength.estimate("P@ssw0rd", reference_year=YEAR)
    (match,) = report.sequence
    assert match.l33t and match.dictionary == strength.COMMON_DICT
    assert any("sustituciones" in s for s in report.suggestions)
    assert any("al revés" in s for s in strength.estimate("drowssap").suggestions)
    assert any("primera letra" in s for s in strength.estimate("Superman").suggestions)


def test_personal_data_lowers_the_estimate():
    alone = strength.estimate("Ruiz1990!", reference_year=YEAR)
    targeted = strength.estimate("Ruiz1990!", ["Laura Ruiz"], reference_year=YEAR)
    assert targeted.guesses < alone.guesses
    assert any(m.dictionary == strength.CONTEXT_DICT for m in targeted.sequence)


def test_more_entropy_more_guesses():
    assert (
        strength.estimate("caballo", reference_year=YEAR).guesses
        < strength.estimate("caballo-nube", reference_year=YEAR).guesses
        < strength.estimate("caballo-nube-reloj-tigre", reference_year=YEAR).guesses
    )


def test_tokens_never_appear_in_repr():
    report = strength.estimate("supersecreto123", reference_year=YEAR)
    assert "supersecreto" not in repr(report)


def test_long_and_odd_inputs_are_fast_and_safe():
    import time

    for pw in ["", "a", "🙂🙂🙂", "ñandú", "x" * 500, "Ab1!" * 100]:
        start = time.perf_counter()
        report = strength.estimate(pw, reference_year=YEAR)
        assert time.perf_counter() - start < 2
        assert 0 <= report.score <= 4
    assert strength.estimate("x" * 500).truncated


def test_format_duration():
    assert strength.format_duration(0.5) == "menos de un segundo"
    assert strength.format_duration(1) == "1 segundo"
    assert strength.format_duration(90) == "2 minutos"
    assert strength.format_duration(86_400 * 3) == "3 días"
    assert strength.format_duration(1e12) == "siglos"


def test_nist_policy():
    assert strength.check_policy("una frase bastante larga de verdad").ok
    result = strength.check_policy("password")
    assert not result.ok and len(result.problems) == 2
    assert strength.check_policy("ochochar", multi_factor=True).ok
    assert not strength.check_policy("lauraruiz", multi_factor=True, user_inputs=["lauraruiz"]).ok
    # Sin reglas de composición: solo minúsculas y espacios es válido si es largo.
    assert strength.check_policy("todo en minusculas y sin numeros").ok


# ─── Filtraciones (k-anonimato) ─────────────────────────────────────────────


def test_hibp_sends_only_the_prefix():
    sent: list[str] = []
    prefix, suffix = breaches.hash_prefix_suffix("password")
    assert (prefix, suffix) == ("5BAA6", "1E4C9B93F3F0682250B6CF8331B7EE68FD8")

    def fake_api(requested: str) -> str:
        sent.append(requested)
        return f"0018A45C4D1DEF81644B54AB7F969B88D65:1\r\n{suffix}:10434004\r\nFFFF:0\r\n"

    assert breaches.pwned_count("password", fetch=fake_api) == 10434004
    assert sent == ["5BAA6"]
    assert breaches.pwned_count("no-filtrada-k8#2", fetch=lambda p: "ABC:3\n") == 0
