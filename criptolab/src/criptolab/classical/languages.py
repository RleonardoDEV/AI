"""Alfabetos y frecuencias de letras por idioma.

Frecuencias aproximadas en porcentaje (fuente: Wikipedia, «Frecuencia de
aparición de letras», que recopila varios corpus). Son valores típicos de
textos largos: con pocos cientos de letras la muestra se desvía bastante.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field

LATIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SPANISH = "ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"

_ES = {
    "A": 12.53, "B": 1.42, "C": 4.68, "D": 5.86, "E": 13.68, "F": 0.69, "G": 1.01,
    "H": 0.70, "I": 6.25, "J": 0.44, "K": 0.02, "L": 4.97, "M": 3.15, "N": 6.71,
    "Ñ": 0.31, "O": 8.68, "P": 2.51, "Q": 0.88, "R": 6.87, "S": 7.98, "T": 4.63,
    "U": 3.93, "V": 0.90, "W": 0.01, "X": 0.22, "Y": 0.90, "Z": 0.52,
}  # fmt: skip

_EN = {
    "A": 8.167, "B": 1.492, "C": 2.782, "D": 4.253, "E": 12.702, "F": 2.228, "G": 2.015,
    "H": 6.094, "I": 6.966, "J": 0.153, "K": 0.772, "L": 4.025, "M": 2.406, "N": 6.749,
    "O": 7.507, "P": 1.929, "Q": 0.095, "R": 5.987, "S": 6.327, "T": 9.056, "U": 2.758,
    "V": 0.978, "W": 2.360, "X": 0.150, "Y": 1.974, "Z": 0.074,
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Language:
    code: str
    name: str
    alphabet: str
    _raw: Mapping[str, float] = field(repr=False)

    @property
    def frequencies(self) -> dict[str, float]:
        """Probabilidades normalizadas (suman 1) sobre el alfabeto del idioma."""
        total = sum(self._raw[c] for c in self.alphabet)
        return {c: self._raw[c] / total for c in self.alphabet}

    @property
    def index_of_coincidence(self) -> float:
        """IC esperado: probabilidad de que dos letras al azar del idioma coincidan (Σ p²)."""
        return sum(p * p for p in self.frequencies.values())

    @property
    def random_index_of_coincidence(self) -> float:
        """IC de un texto aleatorio uniforme: 1/m."""
        return 1 / len(self.alphabet)


ES = Language("es", "español", SPANISH, _ES)
EN = Language("en", "inglés", LATIN, _EN)
LANGUAGES = {ES.code: ES, EN.code: EN}


def normalize(text: str, alphabet: str = SPANISH) -> str:
    """Quita tildes y diéresis (Á→A, ü→u) conservando las letras propias del alfabeto (Ñ).

    Mantiene mayúsculas/minúsculas y el resto de caracteres. Históricamente los
    cifrados clásicos trabajaban sin tildes; así no se filtran letras sin cifrar.
    """
    out = []
    for char in text:
        if char.upper() in alphabet:
            out.append(char)
            continue
        decomposed = unicodedata.normalize("NFD", char)
        base = "".join(c for c in decomposed if not unicodedata.combining(c))
        out.append(base if len(base) == 1 and base.upper() in alphabet else char)
    return "".join(out)


def letters_only(text: str, alphabet: str) -> str:
    """Solo las letras del alfabeto, en mayúsculas."""
    return "".join(c for c in text.upper() if c in alphabet)
