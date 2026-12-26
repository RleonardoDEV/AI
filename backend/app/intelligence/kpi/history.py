"""Qué semanas de una cartera se pueden poner una junto a otra."""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median

# Parte de los proyectos habituales que hace falta para que una semana cuente.
_ENOUGH = 0.8


def comparable_weeks(counts: Sequence[int]) -> list[bool]:
    """Las semanas con casi tantos proyectos como es habitual. La última es la de hoy.

    Un arranque con uno solo, o una foto que se quedó a medias, dibujarían un salto que
    no existió. Se mide contra lo habitual y no contra los de hoy: si no, crear unos
    cuantos proyectos borraría la historia de los que ya había.
    """
    usual = [c for c in counts[:-1] if c]
    needed = _ENOUGH * median(usual) if usual else 0
    return [c > 0 and c >= needed for c in counts]
