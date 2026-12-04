"""¿Aparece esta contraseña en filtraciones? Consulta con k-anonimato (HIBP).

El servicio Pwned Passwords de Have I Been Pwned permite comprobarlo SIN enviar
la contraseña ni su hash completo:

1. Se calcula SHA-1(contraseña) en local.
2. Solo se envían los 5 primeros caracteres hexadecimales del hash.
3. El servidor responde con los ~800 sufijos que empiezan así, y la comparación
   final se hace en local.

El servidor no puede saber cuál de esos cientos de hashes era el nuestro
(k-anonimato). Con la cabecera "Add-Padding" la respuesta además se rellena
con entradas falsas para que su tamaño no delate nada.

SHA-1 se usa aquí porque es lo que exige el protocolo para indexar, no para
proteger nada: la contraseña nunca sale del equipo.
"""

from __future__ import annotations

import hashlib
import urllib.request
from collections.abc import Callable

from criptolab import __version__

API_URL = "https://api.pwnedpasswords.com/range/"
Fetcher = Callable[[str], str]


def hash_prefix_suffix(password: str) -> tuple[str, str]:
    digest = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
    return digest[:5], digest[5:]


def _fetch_range(prefix: str) -> str:
    request = urllib.request.Request(  # noqa: S310 - URL fija https
        API_URL + prefix,
        headers={"User-Agent": f"criptolab/{__version__}", "Add-Padding": "true"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
        body: bytes = response.read()
    return body.decode("utf-8")


def pwned_count(password: str, fetch: Fetcher | None = None) -> int:
    """Número de veces que la contraseña aparece en filtraciones conocidas (0 = ninguna)."""
    prefix, suffix = hash_prefix_suffix(password)
    body = (fetch or _fetch_range)(prefix)
    for line in body.splitlines():
        candidate, _, count = line.strip().partition(":")
        if candidate.upper() == suffix:
            return int(count or 0)
    return 0
