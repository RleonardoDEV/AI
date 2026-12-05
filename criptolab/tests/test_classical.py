from __future__ import annotations

import random

import pytest

from criptolab.classical import analysis, ciphers
from criptolab.classical.languages import EN, ES, LATIN, SPANISH, letters_only, normalize
from criptolab.classical.samples import QUIJOTE
from criptolab.errors import ParameterError

TEXT = normalize(QUIJOTE)

ENGLISH_TEXT = (
    "It was the best of times, it was the worst of times, it was the age of wisdom, it was "
    "the age of foolishness, it was the epoch of belief, it was the epoch of incredulity, it "
    "was the season of Light, it was the season of Darkness, it was the spring of hope, it "
    "was the winter of despair, we had everything before us, we had nothing before us, we "
    "were all going direct to Heaven, we were all going direct the other way"
)


def test_frequency_tables_are_sane():
    for language in (ES, EN):
        assert sum(language.frequencies.values()) == pytest.approx(1.0)
        assert set(language.frequencies) == set(language.alphabet)
    assert 0.072 < ES.index_of_coincidence < 0.078
    assert 0.064 < EN.index_of_coincidence < 0.068
    assert analysis.index_of_coincidence(TEXT, SPANISH) == pytest.approx(
        ES.index_of_coincidence, abs=0.005
    )


def test_normalize_keeps_enye_only_in_spanish():
    assert normalize("Canción ÑANDÚ pingüino") == "Cancion ÑANDU pinguino"
    assert normalize("año", LATIN) == "ano"
    assert normalize("¿Qué?") == "¿Que?"


def test_caesar_classic_example():
    # El ejemplo de Suetonio con el alfabeto latino de 26 letras.
    assert ciphers.caesar_encrypt("Veni, vidi, vici", 3, LATIN) == "Yhql, ylgl, ylfl"
    assert ciphers.caesar_encrypt("zZ", 1, SPANISH) == "aA"
    assert ciphers.caesar_encrypt("nñ", 1, SPANISH) == "ño"


@pytest.mark.parametrize("shift", [0, 1, 13, 26, 100, -5])
def test_caesar_roundtrip(shift):
    assert ciphers.caesar_decrypt(ciphers.caesar_encrypt(TEXT, shift), shift) == TEXT


def test_vigenere_known_answer():
    # Ejemplo clásico de Wikipedia (alfabeto de 26 letras).
    assert ciphers.vigenere_encrypt("ATTACKATDAWN", "LEMON", LATIN) == "LXFOPVEFRNHR"
    assert ciphers.vigenere_decrypt("LXFOPVEFRNHR", "LEMON", LATIN) == "ATTACKATDAWN"


def test_vigenere_preserves_case_and_punctuation():
    encrypted = ciphers.vigenere_encrypt("Hola, Mundo!", "CLAVE")
    assert encrypted[4:6] == ", " and encrypted[-1] == "!"
    assert encrypted[0].isupper() and encrypted[1].islower()
    assert ciphers.vigenere_decrypt(encrypted, "clave") == "Hola, Mundo!"


@pytest.mark.parametrize("key", ["", "abc1", "clave!"])
def test_vigenere_invalid_keys(key):
    with pytest.raises(ParameterError):
        ciphers.vigenere_encrypt("texto", key)


def test_affine():
    encrypted = ciphers.affine_encrypt(TEXT, 5, 8)
    assert ciphers.affine_decrypt(encrypted, 5, 8) == TEXT
    with pytest.raises(ParameterError):
        ciphers.affine_encrypt("x", 3, 1)  # gcd(3, 27) = 3
    assert len(ciphers.affine_keys(SPANISH)) == 18 * 27  # φ(27) · 27
    assert len(ciphers.affine_keys(LATIN)) == 12 * 26  # φ(26) · 26


def test_break_caesar_spanish_and_english():
    best = analysis.break_caesar(ciphers.caesar_encrypt(TEXT, 11))[0]
    assert best.shift == 11 and best.plaintext == TEXT
    english = analysis.break_caesar(ciphers.caesar_encrypt(ENGLISH_TEXT, 7, LATIN), EN)[0]
    assert english.shift == 7


def test_break_affine():
    best = analysis.break_affine(ciphers.affine_encrypt(TEXT, 7, 20))[0]
    assert (best.a, best.b) == (7, 20)


@pytest.mark.parametrize(
    "key", ["Z", "SOL", "LIMON", "ÑANDU", "QUIJOTE", "CRIPTOGRAFIA", "SEGURIDADINFORMATICA"]
)
def test_break_vigenere(key):
    result = analysis.break_vigenere(ciphers.vigenere_encrypt(TEXT, key))
    assert result.key == key
    assert result.plaintext == TEXT
    assert result.period == len(key)


def test_break_vigenere_random_keys():
    rng = random.Random(42)
    for _ in range(40):
        key = "".join(rng.choice(SPANISH) for _ in range(rng.randint(2, 16)))
        result = analysis.break_vigenere(ciphers.vigenere_encrypt(TEXT, key))
        # La clave hallada puede ser una equivalente más corta ("AA" ≡ "A").
        assert ciphers.vigenere_encrypt(TEXT, result.key) == ciphers.vigenere_encrypt(TEXT, key)


def test_kasiski_votes_for_the_period():
    letters = letters_only(ciphers.vigenere_encrypt(TEXT, "LIMON"), SPANISH)
    votes = analysis.kasiski(letters, SPANISH)
    assert max(votes, key=lambda p: (votes[p], -p)) == 5


def test_minimal_period_reduction():
    assert analysis._minimal_period([3, 7, 3, 7, 3, 7]) == [3, 7]
    assert analysis._minimal_period([1, 2, 3]) == [1, 2, 3]


def test_too_short_text():
    with pytest.raises(ParameterError):
        analysis.break_vigenere("ABC")
