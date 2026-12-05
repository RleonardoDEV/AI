"""Cifrados clásicos: César, Vigenère y afín.

Todos trabajan sobre un alfabeto (por defecto el español de 27 letras, con Ñ),
conservan mayúsculas/minúsculas y dejan intactos los caracteres que no son
letras del alfabeto (espacios, signos, dígitos).
"""

from __future__ import annotations

import math
from collections.abc import Callable

from criptolab.classical.languages import SPANISH
from criptolab.errors import ParameterError


def _map_letters(text: str, alphabet: str, transform: Callable[[int, int], int]) -> str:
    """Aplica `transform(índice_letra, nº_de_letra_cifrada)` a cada letra del alfabeto."""
    index = {c: i for i, c in enumerate(alphabet)}
    out = []
    position = 0
    for char in text:
        upper = char.upper()
        if len(upper) == 1 and upper in index:
            new = alphabet[transform(index[upper], position) % len(alphabet)]
            out.append(new if char.isupper() else new.lower())
            position += 1
        else:
            out.append(char)
    return "".join(out)


# ─── César ──────────────────────────────────────────────────────────────────


def caesar_encrypt(text: str, shift: int, alphabet: str = SPANISH) -> str:
    """Desplaza cada letra `shift` posiciones. Solo hay len(alfabeto) claves posibles."""
    return _map_letters(text, alphabet, lambda i, _: i + shift)


def caesar_decrypt(text: str, shift: int, alphabet: str = SPANISH) -> str:
    return caesar_encrypt(text, -shift, alphabet)


# ─── Vigenère ───────────────────────────────────────────────────────────────


def _key_shifts(key: str, alphabet: str) -> list[int]:
    index = {c: i for i, c in enumerate(alphabet)}
    shifts = [index[c] for c in key.upper() if c in index]
    if not shifts or len(shifts) != len([c for c in key if not c.isspace()]):
        raise ParameterError(f"la clave debe contener solo letras de {alphabet}")
    return shifts


def vigenere_encrypt(text: str, key: str, alphabet: str = SPANISH) -> str:
    """César polialfabético: la letra n se desplaza según la letra n mod |clave| de la clave.

    Fue "le chiffre indéchiffrable" durante 300 años, hasta que Kasiski (1863) y
    Friedman (1920) mostraron cómo hallar la longitud de la clave.
    """
    shifts = _key_shifts(key, alphabet)
    return _map_letters(text, alphabet, lambda i, n: i + shifts[n % len(shifts)])


def vigenere_decrypt(text: str, key: str, alphabet: str = SPANISH) -> str:
    shifts = _key_shifts(key, alphabet)
    return _map_letters(text, alphabet, lambda i, n: i - shifts[n % len(shifts)])


# ─── Afín ───────────────────────────────────────────────────────────────────


def _check_affine(a: int, alphabet: str) -> int:
    m = len(alphabet)
    if math.gcd(a, m) != 1:
        raise ParameterError(f"a={a} no es invertible módulo {m}: gcd(a, {m}) debe ser 1")
    return pow(a, -1, m)


def affine_encrypt(text: str, a: int, b: int, alphabet: str = SPANISH) -> str:
    """E(x) = a·x + b (mod m). Con m=27 solo hay φ(27)·27 = 486 claves."""
    _check_affine(a, alphabet)
    return _map_letters(text, alphabet, lambda i, _: a * i + b)


def affine_decrypt(text: str, a: int, b: int, alphabet: str = SPANISH) -> str:
    inverse = _check_affine(a, alphabet)
    return _map_letters(text, alphabet, lambda i, _: inverse * (i - b))


def affine_keys(alphabet: str = SPANISH) -> list[tuple[int, int]]:
    m = len(alphabet)
    return [(a, b) for a in range(1, m) if math.gcd(a, m) == 1 for b in range(m)]
