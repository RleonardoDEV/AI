"""Seis formas de romper RSA "de libro" sin factorizar a lo bruto.

Ninguno de estos ataques rompe RSA bien usado (OAEP/PSS, e=65537, primos
aleatorios independientes de ≥1536 bits). Todos explotan una mala decisión:

1. e pequeño y sin relleno: si mᵉ < n, el "cifrado" es una potencia entera.
2. Håstad: el mismo mensaje a 3 destinatarios con e=3 → TCR + raíz cúbica.
3. Módulo común: dos exponentes coprimos sobre el mismo n → Bézout.
4. Wiener: d < n^¼/3 → d aparece en la fracción continua de e/n.
5. Fermat: p y q demasiado cercanos → n = a² − b².
6. Factor común: dos claves que comparten un primo (mal generador
   aleatorio; Heninger et al. encontraron miles en Internet en 2012) → mcd.
7. (Bonus) Maleabilidad: c·sᵉ se descifra como m·s.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from math import gcd

from criptolab.attacks.common import DemoReport
from criptolab.edu import rsa
from criptolab.edu.numtheory import (
    common_factor,
    continued_fraction,
    convergents,
    crt,
    egcd,
    fermat_factor,
    iroot,
    modinv,
    next_prime,
    random_prime,
)
from criptolab.errors import AttackError


def small_exponent_attack(c: int, e: int) -> int:
    root, exact = iroot(c, e)
    if not exact:
        raise AttackError("mᵉ ≥ n: el cifrado dio la vuelta al módulo")
    return root


def hastad_broadcast(ciphertexts: Sequence[int], moduli: Sequence[int], e: int) -> int:
    if len(ciphertexts) < e:
        raise AttackError(f"hacen falta al menos e={e} cifrados")
    combined = crt(ciphertexts[:e], moduli[:e])  # = mᵉ exacto, porque mᵉ < n1·n2·n3
    return small_exponent_attack(combined, e)


def common_modulus_attack(n: int, e1: int, c1: int, e2: int, c2: int) -> int:
    g, a, b = egcd(e1, e2)
    if g != 1:
        raise AttackError("los exponentes no son coprimos")
    # m = c1^a · c2^b mod n; un exponente negativo es una potencia del inverso.
    part1 = pow(modinv(c1, n), -a, n) if a < 0 else pow(c1, a, n)
    part2 = pow(modinv(c2, n), -b, n) if b < 0 else pow(c2, b, n)
    return part1 * part2 % n


def wiener_attack(e: int, n: int) -> int:
    for k, d in convergents(continued_fraction(e, n)):
        if k == 0 or (e * d - 1) % k:
            continue
        phi = (e * d - 1) // k
        s = n - phi + 1  # = p + q
        discriminant = s * s - 4 * n
        if discriminant >= 0:
            root, exact = iroot(discriminant, 2)
            if exact and (s + root) % 2 == 0:
                return d
    raise AttackError("d no es lo bastante pequeño para el ataque de Wiener")


def wiener_vulnerable_key(bits: int = 1024) -> rsa.PrivateKey:
    """Clave con d diminuto (tentador para descifrar más rápido... y fatal)."""
    while True:
        p, q = random_prime(bits // 2), random_prime(bits // 2)
        if not p < q < 2 * p and not q < p < 2 * q:
            continue
        phi = (p - 1) * (q - 1)
        d_bits = (p * q).bit_length() // 4 - 4  # d < n^¼ / 3 con margen
        d = secrets.randbits(d_bits) | 1
        if gcd(d, phi) == 1:
            return rsa.PrivateKey(p, q, modinv(d, phi), d)


def demo() -> DemoReport:
    report = DemoReport(
        id="rsa",
        title="RSA de libro: seis ataques clásicos (y uno de regalo)",
        weakness="RSA sin relleno o con parámetros mal elegidos",
        lesson="RSA-OAEP/PSS, e=65537 y primos aleatorios de ≥1536 bits; o mejor, X25519/Ed25519",
    )
    message = b"Reunion secreta: lunes 9:00"
    m = rsa.to_int(message)
    results: list[bool] = []

    def outcome(description: str, ok: bool, detail: str) -> None:
        results.append(ok)
        report.log(description)
        report.log(f"   → {detail}")

    key3 = rsa.generate(1024, e=3)
    recovered = small_exponent_attack(key3.public.encrypt(m), 3)
    outcome(
        "1) e=3 sin relleno: el mensaje es corto, m³ < n y c = m³ sin reducir: m = ∛c",
        recovered == m,
        repr(rsa.to_bytes(recovered)),
    )

    keys = [rsa.generate(1024, e=3) for _ in range(3)]
    broadcast = [k.public.encrypt(m) for k in keys]
    recovered = hastad_broadcast(broadcast, [k.n for k in keys], 3)
    outcome(
        "2) Håstad: el mismo mensaje a 3 personas con e=3 → TCR da m³ exacto → ∛",
        recovered == m,
        repr(rsa.to_bytes(recovered)),
    )

    shared = rsa.generate(1024)
    phi = (shared.p - 1) * (shared.q - 1)
    e2 = next(e for e in (65539, 65543, 65551) if gcd(e, phi) == 1)
    c1, c2 = pow(m, 65537, shared.n), pow(m, e2, shared.n)
    recovered = common_modulus_attack(shared.n, 65537, c1, e2, c2)
    outcome(
        f"3) Módulo común: el mismo n con e1=65537 y e2={e2}; Bézout: a·e1 + b·e2 = 1",
        recovered == m,
        f"m = c1ᵃ·c2ᵇ mod n = {rsa.to_bytes(recovered)!r}",
    )

    weak = wiener_vulnerable_key()
    d = wiener_attack(weak.e, weak.n)
    outcome(
        f"4) Wiener: d de solo {weak.d.bit_length()} bits (< n^¼/3) para descifrar más rápido",
        d == weak.d,
        f"d aparece entre las convergentes de la fracción continua de e/n: {d == weak.d}",
    )

    p = random_prime(512)
    q = next_prime(p + secrets.randbelow(2**20))
    factors = fermat_factor(p * q)
    outcome(
        "5) Primos demasiado cercanos (|p − q| < 2²⁰) en un n de 1024 bits",
        factors == (p, q),
        f"Fermat (n = a² − b²) factoriza al instante: {factors == (p, q)}",
    )

    common = random_prime(512)
    n1, n2 = common * random_prime(512), common * random_prime(512)
    found = common_factor(n1, n2)
    outcome(
        "6) Dos claves públicas comparten un primo (generador aleatorio defectuoso)",
        found == common,
        f"mcd(n1, n2) = p rompe las dos claves: {found == common}",
    )

    victim = rsa.generate(1024)
    amount = 100
    tampered = victim.public.encrypt(amount) * victim.public.encrypt(10) % victim.n
    outcome(
        f"7) Maleabilidad: se intercepta el cifrado de {amount} y se multiplica por 10ᵉ mod n",
        victim.decrypt(tampered) == amount * 10,
        f"la víctima descifra {victim.decrypt(tampered)} (nadie tocó la clave)",
    )

    report.success = all(results)
    return report
