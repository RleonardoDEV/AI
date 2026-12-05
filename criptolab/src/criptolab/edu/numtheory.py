"""Teoría de números para RSA y sus ataques (enteros de precisión arbitraria)."""

from __future__ import annotations

import secrets
from collections.abc import Iterator, Sequence
from math import gcd, isqrt

_SMALL_PRIMES = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71)


def egcd(a: int, b: int) -> tuple[int, int, int]:
    """Euclides extendido: devuelve (g, x, y) con a·x + b·y = g = gcd(a, b)."""
    x0, y0, x1, y1 = 1, 0, 0, 1
    while b:
        q, a, b = a // b, b, a % b
        x0, x1 = x1, x0 - q * x1
        y0, y1 = y1, y0 - q * y1
    return a, x0, y0


def modinv(a: int, m: int) -> int:
    g, x, _ = egcd(a % m, m)
    if g != 1:
        raise ValueError(f"{a} no tiene inverso módulo {m}")
    return x % m


def iroot(x: int, n: int) -> tuple[int, bool]:
    """Raíz n-ésima entera por defecto y si es exacta (Newton con enteros)."""
    if x < 0 or n < 1:
        raise ValueError("raíz de un número negativo o índice no válido")
    if x < 2:
        return x, True
    guess = 1 << (x.bit_length() // n + 1)
    while True:
        better = ((n - 1) * guess + x // guess ** (n - 1)) // n
        if better >= guess:
            break
        guess = better
    while guess**n > x:
        guess -= 1
    while (guess + 1) ** n <= x:
        guess += 1
    return guess, guess**n == x


def crt(residues: Sequence[int], moduli: Sequence[int]) -> int:
    """Teorema chino del resto: x ≡ r_i (mod m_i) con módulos coprimos dos a dos."""
    x, modulus = 0, 1
    for r, m in zip(residues, moduli, strict=True):
        g, p, _ = egcd(modulus, m)
        if g != 1:
            raise ValueError("los módulos deben ser coprimos")
        x = (x + (r - x) * p % m * modulus) % (modulus * m)
        modulus *= m
    return x


def is_probable_prime(n: int, rounds: int = 40) -> bool:
    """Miller–Rabin. Probabilidad de error ≤ 4^-rounds para un compuesto."""
    if n < 2:
        return False
    for p in _SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d, s = n - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for _ in range(rounds):
        a = 2 + secrets.randbelow(n - 3)
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def random_prime(bits: int) -> int:
    """Primo aleatorio de exactamente `bits` bits (los dos bits altos a 1)."""
    if bits < 8:
        raise ValueError("demasiado pequeño")
    while True:
        candidate = secrets.randbits(bits) | (0b11 << (bits - 2)) | 1
        if is_probable_prime(candidate):
            return candidate


def next_prime(n: int) -> int:
    candidate = n + 1 if n % 2 == 0 else n + 2
    candidate |= 1
    while not is_probable_prime(candidate):
        candidate += 2
    return candidate


def continued_fraction(numerator: int, denominator: int) -> list[int]:
    terms = []
    while denominator:
        q = numerator // denominator
        terms.append(q)
        numerator, denominator = denominator, numerator - q * denominator
    return terms


def convergents(terms: Sequence[int]) -> Iterator[tuple[int, int]]:
    """Aproximaciones racionales h/k sucesivas de una fracción continua."""
    h_prev, h = 1, terms[0] if terms else 0
    k_prev, k = 0, 1
    if terms:
        yield h, k
    for a in terms[1:]:
        h_prev, h = h, a * h + h_prev
        k_prev, k = k, a * k + k_prev
        yield h, k


def fermat_factor(n: int, max_steps: int = 1_000_000) -> tuple[int, int] | None:
    """n = a² - b² = (a-b)(a+b). Instantáneo si los dos primos están muy cerca."""
    a = isqrt(n)
    if a * a < n:
        a += 1
    for _ in range(max_steps):
        b2 = a * a - n
        b = isqrt(b2)
        if b * b == b2:
            return a - b, a + b
        a += 1
    return None


def common_factor(n1: int, n2: int) -> int | None:
    g = gcd(n1, n2)
    return g if 1 < g < max(n1, n2) else None
