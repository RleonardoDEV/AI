"""Contraseñas guardadas con un hash rápido y sin sal: cómo cae una base de datos.

Con SHA-256 "a secas":
* dos usuarios con la misma contraseña tienen el mismo hash (se nota a simple vista);
* un diccionario de contraseñas comunes se prueba a cientos de miles por
  segundo en Python (miles de millones en una GPU);
* se pueden precalcular tablas una vez y reutilizarlas contra cualquier filtración.

Con Argon2id y sal única por usuario, cada intento cuesta decenas de
milisegundos y 64 MiB de RAM, y hay que repetir el trabajo para cada usuario.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Iterable, Mapping

from criptolab.attacks.common import DemoReport
from criptolab.crypto.kdf import default_params
from criptolab.passwords.hashing import hash_password, verify_password
from criptolab.passwords.resources_loader import common_passwords

USERS = {
    "ana": "123456",
    "luis": "tequiero",
    "marta": "123456",
    "pablo": "Barcelona2024",
    "sofia": "dragon",
    "jorge": "templo-espada-llegar-noche-cola",
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def leaked_database() -> dict[str, str]:
    return {user: _sha256(password) for user, password in USERS.items()}


def candidates(wordlist: Iterable[str]) -> Iterable[str]:
    """Diccionario + reglas típicas de los crackers: mayúscula inicial y años al final."""
    for word in wordlist:
        yield word
        yield word.capitalize()
        for year in range(1990, 2027):
            yield f"{word}{year}"
            yield f"{word.capitalize()}{year}"


def dictionary_attack(hashes: Mapping[str, str], wordlist: Iterable[str]) -> dict[str, str]:
    wanted: dict[str, list[str]] = {}
    for user, digest in hashes.items():
        wanted.setdefault(digest, []).append(user)
    cracked: dict[str, str] = {}
    for candidate in candidates(wordlist):
        users = wanted.get(_sha256(candidate))
        if users:
            for user in users:
                cracked[user] = candidate
    return cracked


def demo() -> DemoReport:
    report = DemoReport(
        id="hash-sin-sal",
        title="Contraseñas con SHA-256 sin sal: el diccionario gana",
        weakness="hash rápido, sin sal y sin coste de memoria",
        lesson="Argon2id (o scrypt) con sal única por usuario; ver criptolab.passwords.hashing",
    )
    leaked = leaked_database()
    report.log("Base de datos filtrada (usuario → SHA-256):")
    for user, digest in leaked.items():
        report.log(f"   {user:<6} {digest[:32]}…")
    report.log("   ana y marta tienen el MISMO hash: misma contraseña, sin necesidad de romperla.")

    words = list(common_passwords())
    start = time.perf_counter()
    cracked = dictionary_attack(leaked, words)
    elapsed = time.perf_counter() - start
    tried = sum(1 for _ in candidates(words))
    report.log("")
    report.log("El atacante prueba la lista de contraseñas más comunes con las reglas típicas")
    report.log("(mayúscula inicial, año al final). Una GPU iría miles de veces más rápido.")
    rate = tried / max(elapsed, 1e-9)
    report.log(f"Diccionario de {len(words)} palabras + reglas = {tried} candidatas")
    report.log(f"en {elapsed:.2f} s ({rate:,.0f} hashes/s con Python en un solo núcleo):")
    for user in USERS:
        report.log(f"   {user:<6} → {cracked.get(user, '(no encontrada)')}")

    params = default_params()
    start = time.perf_counter()
    stored = hash_password("123456", params)
    cost = max(time.perf_counter() - start, 1e-6)
    salted_again = hash_password("123456", params)
    hours = tried * cost / 3600
    report.log("")
    report.log(f"Con {params.describe()} y sal aleatoria por usuario:")
    report.log(f"   cada intento cuesta {cost * 1000:.0f} ms → ese diccionario tardaría")
    report.log(f"   {hours:.1f} horas POR USUARIO (y hay que repetirlo para cada uno)")
    report.log("   y la misma contraseña da hashes distintos:")
    report.log(f"   …{stored[-16:]} ≠ …{salted_again[-16:]}")
    weak_users = {"ana", "luis", "marta", "pablo", "sofia"}
    report.success = (
        set(cracked) == weak_users
        and stored != salted_again
        and verify_password("123456", salted_again)
    )
    return report
