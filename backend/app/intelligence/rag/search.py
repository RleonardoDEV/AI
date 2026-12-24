"""Búsqueda por palabras en los documentos de proyecto (BM25).

No envía nada fuera ni necesita un modelo de embeddings: funciona sin claves y con
los documentos sin salir del servidor. Con pocos miles de fragmentos responde en
milisegundos.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")

_K1, _B = 1.4, 0.7
# Un fragmento con instrucciones incrustadas no se oculta, pero pesa menos.
FLAGGED_WEIGHT = 0.35

_STOPWORDS = frozenset(
    """a al algo algun alguna ante antes asi aun con contra cual cuales cuando cuanto de del
    desde dice dicen dijo donde el ella en entre era es esa ese eso esta estan este esto ha han
    hasta hay la las le les lo los mas me mi muy no nos o para pero por porque pone que quien
    se sea ser si sin sobre son su sus tambien te tiene todo un una uno unos y ya documento
    documentos proyecto""".split()  # noqa: SIM905
)


def normalize(text: str) -> str:
    """Minúsculas y sin acentos: «Migración» y «migracion» son la misma palabra."""
    plain = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in plain if not unicodedata.combining(c))


def stem(word: str) -> str:
    """Une singular, plural y género. Basta para buscar, no pretende ser gramática."""
    if len(word) > 5 and word.endswith("es"):
        word = word[:-2]
    elif len(word) > 4 and word.endswith("s"):
        word = word[:-1]
    return word[:-1] if len(word) > 4 and word[-1] in "aeo" else word


def terms(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", normalize(text))
    return [stem(w) for w in words if len(w) > 1 and w not in _STOPWORDS]


@dataclass(frozen=True, slots=True)
class Hit(Generic[T]):
    item: T
    score: float


def rank(
    query: str,
    items: Sequence[T],
    text_of: Callable[[T], str],
    *,
    is_flagged: Callable[[T], bool] = lambda _: False,
    limit: int = 6,
) -> list[Hit[T]]:
    """Los fragmentos más pertinentes. Vacío si ninguno trata de lo que se pregunta."""
    wanted = list(dict.fromkeys(terms(query)))
    if not wanted or not items:
        return []
    bags = [Counter(terms(text_of(i))) for i in items]
    sizes = [sum(b.values()) for b in bags]
    average = sum(sizes) / len(sizes) or 1.0
    present = {t: sum(t in b for b in bags) for t in wanted}
    weights = {t: math.log(1 + (len(bags) - n + 0.5) / (n + 0.5)) for t, n in present.items()}
    total = sum(weights.values())
    hits = []
    for item, bag, size in zip(items, bags, sizes, strict=True):
        matched = [t for t in wanted if bag[t]]
        # Coincidir solo en una palabra suelta de una pregunta larga no es acertar.
        if not matched or sum(weights[t] for t in matched) < 0.3 * total:
            continue
        score = sum(
            weights[t] * bag[t] * (_K1 + 1) / (bag[t] + _K1 * (1 - _B + _B * size / average))
            for t in matched
        )
        hits.append(Hit(item, score * (FLAGGED_WEIGHT if is_flagged(item) else 1.0)))
    return sorted(hits, key=lambda h: -h.score)[:limit]


def excerpt(text: str, query: str, length: int = 320) -> str:
    """La parte del fragmento que responde, cortada por palabras completas."""
    if len(text) <= length:
        return text
    wanted = set(terms(query))
    sentences = re.split(r"(?<=[.;!?])\s+|\n+", text)
    best = max(range(len(sentences)), key=lambda i: len(wanted & set(terms(sentences[i]))))
    result = sentences[best]
    for sentence in sentences[best + 1 :]:
        if len(result) + len(sentence) >= length:
            break
        result = f"{result} {sentence}"
    if len(result) > length:
        result = result[:length].rsplit(" ", 1)[0] + "…"
    return result
