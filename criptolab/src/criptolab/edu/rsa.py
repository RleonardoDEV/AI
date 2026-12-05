"""RSA "de libro de texto" (sin relleno), desde cero.

⚠️  LABORATORIO: RSA sin relleno es determinista y maleable, y con
parámetros mal elegidos se rompe de muchas formas (ver attacks/rsa_attacks.py).
En la práctica: RSA-OAEP para cifrar, RSA-PSS para firmar, claves ≥ 3072
bits... o directamente X25519/Ed25519, como hace `criptolab.crypto`.

    n = p·q,  φ(n) = (p-1)(q-1),  e·d ≡ 1 (mod φ(n))
    cifrar:  c = mᵉ mod n        descifrar:  m = cᵈ mod n
"""

from __future__ import annotations

from dataclasses import dataclass
from math import gcd

from criptolab.edu.numtheory import modinv, random_prime


@dataclass(frozen=True, slots=True)
class PublicKey:
    n: int
    e: int

    def encrypt(self, m: int) -> int:
        if not 0 <= m < self.n:
            raise ValueError("el mensaje debe ser un entero en [0, n)")
        return pow(m, self.e, self.n)

    def verify(self, m: int, signature: int) -> bool:
        return pow(signature, self.e, self.n) == m % self.n


@dataclass(frozen=True, slots=True)
class PrivateKey:
    p: int
    q: int
    e: int
    d: int

    @property
    def n(self) -> int:
        return self.p * self.q

    @property
    def public(self) -> PublicKey:
        return PublicKey(self.n, self.e)

    def decrypt(self, c: int) -> int:
        """Descifrado con el teorema chino del resto (~4 veces más rápido)."""
        dp, dq = self.d % (self.p - 1), self.d % (self.q - 1)
        q_inv = modinv(self.q, self.p)
        m1, m2 = pow(c, dp, self.p), pow(c, dq, self.q)
        return m2 + self.q * ((q_inv * (m1 - m2)) % self.p)

    def sign(self, m: int) -> int:
        return self.decrypt(m % self.n)


def from_primes(p: int, q: int, e: int = 65537) -> PrivateKey:
    phi = (p - 1) * (q - 1)
    if p == q or gcd(e, phi) != 1:
        raise ValueError("p y q deben ser distintos y e coprimo con φ(n)")
    return PrivateKey(p, q, e, modinv(e, phi))


def generate(bits: int = 1024, e: int = 65537) -> PrivateKey:
    while True:
        p, q = random_prime(bits // 2), random_prime(bits - bits // 2)
        if p != q and gcd(e, (p - 1) * (q - 1)) == 1:
            return from_primes(p, q, e)


def to_int(data: bytes) -> int:
    return int.from_bytes(data, "big")


def to_bytes(value: int) -> bytes:
    return value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")
