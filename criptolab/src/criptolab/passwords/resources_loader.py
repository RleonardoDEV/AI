"""Carga de las listas de palabras incluidas en el paquete."""

from __future__ import annotations

from functools import cache
from importlib import resources
from pathlib import Path


def _read_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]


def _packaged(name: str) -> str:
    return (resources.files("criptolab.passwords") / "resources" / name).read_text("utf-8")


@cache
def spanish_words() -> tuple[str, ...]:
    """Lista de palabras para frases de contraseña: sin tildes ni eñes, sin repetidas."""
    return tuple(dict.fromkeys(_read_lines(_packaged("palabras_es.txt"))))


@cache
def common_passwords() -> dict[str, int]:
    """Contraseña → posición en el ranking (1 = la más común)."""
    return _ranked(_read_lines(_packaged("contrasenas_comunes.txt")))


def load_ranked_file(path: Path) -> dict[str, int]:
    """Carga una lista externa (una contraseña por línea, la más común primero)."""
    return _ranked(_read_lines(path.read_text("utf-8", errors="replace")))


def _ranked(entries: list[str]) -> dict[str, int]:
    ranks: dict[str, int] = {}
    for position, entry in enumerate(entries, start=1):
        ranks.setdefault(entry.lower(), position)
    return ranks
