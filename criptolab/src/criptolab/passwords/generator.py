"""Generación de contraseñas y frases de contraseña con un CSPRNG.

Todo el azar sale de `secrets` (el generador criptográfico del sistema
operativo). `random` NO sirve para esto: es predecible a partir de sus salidas
(ver attacks/mersenne.py, donde se clona su estado completo).

La entropía que se informa es EXACTA para el procedimiento usado, no una
aproximación: si se exige al menos un carácter de cada clase, se cuenta con
inclusión-exclusión cuántas cadenas cumplen la regla.
"""

from __future__ import annotations

import math
import secrets
import string
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import combinations

from criptolab.errors import ParameterError
from criptolab.passwords.resources_loader import spanish_words

SYMBOLS = "!#$%&()*+,-./:;<=>?@[]^_{|}~"
AMBIGUOUS = frozenset("Il1|O0o")
MIN_LENGTH, MAX_LENGTH = 4, 1024
MIN_WORDLIST = 16


@dataclass(frozen=True, slots=True)
class GeneratedSecret:
    value: str = field(repr=False)
    entropy_bits: float
    description: str


def count_strings_with_all_classes(length: int, class_sizes: Sequence[int]) -> int:
    """Nº de cadenas de `length` caracteres que contienen al menos uno de cada clase.

    Inclusión-exclusión: Σ_{S ⊆ clases} (-1)^|S| · (N - Σ_{c∈S} |c|)^length
    """
    total = sum(class_sizes)
    count = 0
    for size in range(len(class_sizes) + 1):
        for subset in combinations(class_sizes, size):
            count += (-1) ** size * (total - sum(subset)) ** length
    return count


def generate_password(
    length: int = 20,
    *,
    lowercase: bool = True,
    uppercase: bool = True,
    digits: bool = True,
    symbols: bool = True,
    exclude_ambiguous: bool = False,
) -> GeneratedSecret:
    """Contraseña aleatoria uniforme entre todas las que tienen las clases pedidas."""
    if not MIN_LENGTH <= length <= MAX_LENGTH:
        raise ParameterError(f"la longitud debe estar entre {MIN_LENGTH} y {MAX_LENGTH}")
    selected = [
        chars
        for enabled, chars in (
            (lowercase, string.ascii_lowercase),
            (uppercase, string.ascii_uppercase),
            (digits, string.digits),
            (symbols, SYMBOLS),
        )
        if enabled
    ]
    if exclude_ambiguous:
        selected = ["".join(c for c in chars if c not in AMBIGUOUS) for chars in selected]
    if not selected:
        raise ParameterError("activa al menos una clase de caracteres")
    if length < len(selected):
        raise ParameterError("la longitud no alcanza para incluir todas las clases pedidas")
    alphabet = "".join(selected)
    # Muestreo por rechazo: se repite hasta cumplir la regla. Insertar a mano un
    # carácter de cada clase en posiciones fijas sesgaría la distribución.
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(c in chars for c in candidate) for chars in selected):
            break
    space = count_strings_with_all_classes(length, [len(chars) for chars in selected])
    return GeneratedSecret(
        value=candidate,
        entropy_bits=math.log2(space),
        description=f"{length} caracteres de un alfabeto de {len(alphabet)}",
    )


def generate_passphrase(
    words: int = 7,
    *,
    separator: str = "-",
    wordlist: Sequence[str] | None = None,
    capitalize: bool = False,
) -> GeneratedSecret:
    """Frase de palabras elegidas al azar (estilo diceware).

    Con la lista incluida (~1.366 palabras) cada palabra aporta ~10,4 bits:
    7 palabras ≈ 73 bits. `capitalize` no añade entropía (es determinista).
    """
    pool = list(dict.fromkeys(wordlist if wordlist is not None else spanish_words()))
    if len(pool) < MIN_WORDLIST:
        raise ParameterError(f"la lista necesita al menos {MIN_WORDLIST} palabras distintas")
    if not 1 <= words <= 64:
        raise ParameterError("el número de palabras debe estar entre 1 y 64")
    chosen = [secrets.choice(pool) for _ in range(words)]
    if capitalize:
        chosen = [w.capitalize() for w in chosen]
    return GeneratedSecret(
        value=separator.join(chosen),
        entropy_bits=words * math.log2(len(pool)),
        description=f"{words} palabras de una lista de {len(pool)}",
    )
