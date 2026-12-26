"""Cómo se escriben las cifras dentro de una frase."""

from __future__ import annotations

import pytest

from app import formatting as fmt


@pytest.mark.parametrize(
    ("value", "origin", "goal"),
    [
        (97.0, "del 97 %", "al 97 %"),
        # «Del más del 99 %» no se puede decir.
        (99.9, "de más del 99 %", "a más del 99 %"),
        (0.1, "de menos del 1 %", "a menos del 1 %"),
    ],
)
def test_a_probability_after_a_preposition(value: float, origin: str, goal: str) -> None:
    text = fmt.chance(value)
    assert fmt.of(text).replace(fmt.NBSP, " ") == origin
    assert fmt.to(text).replace(fmt.NBSP, " ") == goal


@pytest.mark.parametrize("text", ["0,83", "23 días", "184.190 €", "sin datos"])
def test_other_figures_take_no_article(text: str) -> None:
    assert fmt.of(text) == f"de {text}"
    assert fmt.to(text) == f"a {text}"


@pytest.mark.parametrize(
    ("items", "text"),
    [
        ([], ""),
        (["riesgos"], "riesgos"),
        (["riesgos", "tareas", "hitos"], "riesgos, tareas e hitos"),
        (["riesgos", "«Integración»"], "riesgos e «Integración»"),
        # Delante de un diptongo no cambia: «cobre y hierro».
        (["cobre", "hierro"], "cobre y hierro"),
    ],
)
def test_a_list_reads_as_a_sentence(items: list[str], text: str) -> None:
    assert fmt.join(items) == text
