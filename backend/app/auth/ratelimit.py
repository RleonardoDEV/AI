"""Límite de intentos por ventana deslizante, en memoria."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from app.errors import RateLimitError


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self._limit = limit
        self._window = window_seconds
        self._hits: defaultdict[str, deque[float]] = defaultdict(deque)

    def check(self, *keys: str) -> None:
        """Cuenta un intento por cada clave y falla si alguna supera el límite."""
        now = time.monotonic()
        for key in keys:
            hits = self._hits[key]
            while hits and now - hits[0] > self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                raise RateLimitError("Demasiados intentos. Espera unos minutos y prueba de nuevo.")
            hits.append(now)
        if len(self._hits) > 10_000:
            self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v})

    def forgive(self, key: str) -> None:
        """Descuenta el último intento: acertar no puede acercar a nadie al límite."""
        if hits := self._hits.get(key):
            hits.pop()

    def clear(self, key: str) -> None:
        self._hits.pop(key, None)
