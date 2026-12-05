"""Criptoanálisis estadístico de cifrados clásicos.

* χ² (chi cuadrado): cuánto se parece una distribución de letras a la del
  idioma. Romper César = probar las m claves y quedarse con la de menor χ².
* Índice de coincidencia (IC): probabilidad de que dos letras al azar del
  texto coincidan. Un cifrado monoalfabético CONSERVA el IC del idioma
  (≈0,0775 en español); un texto aleatorio tiene 1/m (≈0,037).
* Vigenère con clave de longitud L = L cifrados César entrelazados. Si
  partimos el texto en L columnas con la L correcta, cada columna vuelve a
  tener el IC del idioma (Friedman) y se rompe como un César. Kasiski llega a
  lo mismo por otro camino: las repeticiones del criptograma aparecen a
  distancias múltiplo de L.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from criptolab.classical.ciphers import (
    affine_decrypt,
    affine_keys,
    caesar_decrypt,
    vigenere_decrypt,
)
from criptolab.classical.languages import ES, Language, letters_only
from criptolab.errors import ParameterError

MIN_LETTERS_PER_COLUMN = 8
MIN_LETTERS_FOR_PERIOD_SEARCH = 20


def letter_counts(text: str, alphabet: str) -> list[int]:
    counts = Counter(letters_only(text, alphabet))
    return [counts.get(c, 0) for c in alphabet]


def chi_squared(text: str, language: Language) -> float:
    """χ² = Σ (observado - esperado)² / esperado. Menor = más parecido al idioma."""
    counts = letter_counts(text, language.alphabet)
    total = sum(counts)
    if total == 0:
        return math.inf
    freqs = language.frequencies
    return sum(
        (observed - total * freqs[c]) ** 2 / (total * freqs[c])
        for observed, c in zip(counts, language.alphabet, strict=True)
    )


def index_of_coincidence(text: str, alphabet: str) -> float:
    counts = letter_counts(text, alphabet)
    total = sum(counts)
    if total < 2:
        return 0.0
    return sum(n * (n - 1) for n in counts) / (total * (total - 1))


# ─── César ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class CaesarCandidate:
    shift: int
    chi2: float
    plaintext: str


def break_caesar(ciphertext: str, language: Language = ES) -> list[CaesarCandidate]:
    """Prueba todas las claves y las ordena por χ² (la primera es la más probable)."""
    candidates = []
    for shift in range(len(language.alphabet)):
        plaintext = caesar_decrypt(ciphertext, shift, language.alphabet)
        candidates.append(CaesarCandidate(shift, chi_squared(plaintext, language), plaintext))
    return sorted(candidates, key=lambda c: c.chi2)


def _best_shift(column: str, language: Language) -> int:
    alphabet = language.alphabet
    m = len(alphabet)
    counts = letter_counts(column, alphabet)
    total = sum(counts)
    freqs = [language.frequencies[c] for c in alphabet]
    best_shift, best_chi2 = 0, math.inf
    for shift in range(m):
        # Descifrar con `shift` mueve la letra i a la posición (i - shift) mod m.
        chi2 = sum(
            (counts[(j + shift) % m] - total * freqs[j]) ** 2 / (total * freqs[j]) for j in range(m)
        )
        if chi2 < best_chi2:
            best_shift, best_chi2 = shift, chi2
    return best_shift


# ─── Vigenère ───────────────────────────────────────────────────────────────


def columns(text: str, period: int, alphabet: str) -> list[str]:
    letters = letters_only(text, alphabet)
    return [letters[i::period] for i in range(period)]


def average_column_ic(text: str, period: int, alphabet: str) -> float:
    cols = columns(text, period, alphabet)
    return sum(index_of_coincidence(c, alphabet) for c in cols) / period


def kasiski(
    ciphertext: str, alphabet: str, *, min_length: int = 3, max_period: int = 20
) -> dict[int, int]:
    """Cuenta, para cada posible periodo, cuántas distancias entre repeticiones divide."""
    letters = letters_only(ciphertext, alphabet)
    positions: dict[str, list[int]] = defaultdict(list)
    for i in range(len(letters) - min_length + 1):
        positions[letters[i : i + min_length]].append(i)
    votes: Counter[int] = Counter()
    for found in positions.values():
        for a, b in zip(found, found[1:], strict=False):
            distance = b - a
            for period in range(2, max_period + 1):
                if distance % period == 0:
                    votes[period] += 1
    return dict(sorted(votes.items()))


def _minimal_period(key: Sequence[int]) -> list[int]:
    """[3,7,3,7,3,7] → [3,7]: con L=6 sale la clave de L=2 repetida."""
    n = len(key)
    for period in range(1, n + 1):
        if n % period == 0 and all(key[i] == key[i % period] for i in range(n)):
            return list(key[:period])
    return list(key)  # pragma: no cover


@dataclass(frozen=True, slots=True)
class VigenereResult:
    key: str
    plaintext: str
    period: int
    ic_by_period: dict[int, float]
    kasiski_votes: dict[int, int]
    chi2: float


def estimate_period(
    ciphertext: str, language: Language, max_period: int = 20
) -> tuple[int, dict[int, float]]:
    """Menor periodo cuyas columnas recuperan un IC "de idioma" (método de Friedman).

    Los múltiplos del periodo real también dan un IC alto, por eso se elige el
    MENOR periodo que supera el umbral. El umbral está cerca del IC del idioma
    (no a medio camino del aleatorio): si la clave repite letras, un periodo
    incorrecto puede mezclar solo dos o tres desplazamientos y quedar a medias.
    """
    letters = letters_only(ciphertext, language.alphabet)
    usable = min(max_period, max(1, len(letters) // MIN_LETTERS_FOR_PERIOD_SEARCH))
    table = {p: average_column_ic(letters, p, language.alphabet) for p in range(1, usable + 1)}
    gap = language.index_of_coincidence - language.random_index_of_coincidence
    threshold = language.index_of_coincidence - 0.25 * gap
    above = [p for p, ic in table.items() if ic >= threshold]
    if above:
        return min(above), table
    return max(table, key=lambda p: table[p]), table


def break_vigenere(
    ciphertext: str, language: Language = ES, max_period: int = 20
) -> VigenereResult:
    alphabet = language.alphabet
    letters = letters_only(ciphertext, alphabet)
    if len(letters) < 2 * MIN_LETTERS_PER_COLUMN:
        raise ParameterError("texto demasiado corto para un análisis estadístico fiable")
    period, table = estimate_period(letters, language, max_period)
    shifts = [_best_shift(col, language) for col in columns(letters, period, alphabet)]
    shifts = _minimal_period(shifts)
    key = "".join(alphabet[s] for s in shifts)
    plaintext = vigenere_decrypt(ciphertext, key, alphabet)
    return VigenereResult(
        key=key,
        plaintext=plaintext,
        period=len(shifts),
        ic_by_period=table,
        kasiski_votes=kasiski(letters, alphabet, max_period=max_period),
        chi2=chi_squared(plaintext, language),
    )


# ─── Afín ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class AffineCandidate:
    a: int
    b: int
    chi2: float
    plaintext: str


def break_affine(ciphertext: str, language: Language = ES) -> list[AffineCandidate]:
    """Fuerza bruta sobre las φ(m)·m claves, ordenadas por χ²."""
    candidates = [
        AffineCandidate(a, b, chi_squared(p, language), p)
        for a, b in affine_keys(language.alphabet)
        for p in [affine_decrypt(ciphertext, a, b, language.alphabet)]
    ]
    return sorted(candidates, key=lambda c: c.chi2)
