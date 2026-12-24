"""Caché de análisis en memoria.

La clave incluye la revisión del proyecto, así que nunca hay que invalidar: un
cambio produce una clave nueva y la vieja se descarta por antigüedad.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any, TypeVar

import anyio.to_thread

T = TypeVar("T")


class ComputeCache:
    def __init__(self, capacity: int = 512) -> None:
        self._capacity = capacity
        self._items: OrderedDict[Hashable, asyncio.Future[Any]] = OrderedDict()

    def peek(self, key: Hashable) -> asyncio.Future[Any] | None:
        """Resultado ya calculado o en marcha, sin lanzar ningún cálculo."""
        found = self._items.get(key)
        if found is not None:
            self._items.move_to_end(key)
        return found

    async def get(self, key: Hashable, compute: Callable[[], T]) -> T:
        """Calcula una sola vez por clave, aunque lleguen peticiones a la vez."""
        pending: asyncio.Future[T] | None = self.peek(key)
        if pending is not None:
            return await asyncio.shield(pending)

        future: asyncio.Future[T] = asyncio.get_running_loop().create_future()
        self._items[key] = future
        while len(self._items) > self._capacity:
            self._items.popitem(last=False)
        try:
            # Es cálculo puro: en un hilo no bloquea el resto de peticiones.
            value = await anyio.to_thread.run_sync(compute)
        except BaseException as exc:
            self._items.pop(key, None)
            if isinstance(exc, Exception):
                future.set_exception(exc)
                future.exception()
            else:
                future.cancel()
            raise
        future.set_result(value)
        return value
