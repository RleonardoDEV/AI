"""Eventos en vivo: lo que cambia en un dispositivo se ve en los demás.

El bus es local al proceso, suficiente para el despliegue previsto (una API). Con
varias réplicas habría que apoyarlo en LISTEN/NOTIFY de PostgreSQL.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TypeAlias

_QUEUE_SIZE = 200


@dataclass(frozen=True, slots=True)
class Event:
    """Solo dice qué ha cambiado. El cliente vuelve a pedirlo con sus permisos."""

    kind: str
    project_id: uuid.UUID | None = None
    # Solo para esta persona. Vacío = para todo el espacio.
    user_id: uuid.UUID | None = None


# Lo que falta por entregar a un cliente. `None` = no habrá más: el servidor se para.
Queue: TypeAlias = asyncio.Queue[Event | None]


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[uuid.UUID, set[Queue]] = defaultdict(set)
        self._is_closed = False

    @contextmanager
    def subscribe(self, tenant_id: uuid.UUID) -> Iterator[Queue]:
        queue: Queue = asyncio.Queue(maxsize=_QUEUE_SIZE)
        self._subscribers[tenant_id].add(queue)
        if self._is_closed:
            queue.put_nowait(None)
        try:
            yield queue
        finally:
            self._subscribers[tenant_id].discard(queue)

    def publish(self, tenant_id: uuid.UUID, event: Event) -> None:
        for queue in list(self._subscribers.get(tenant_id, ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # Un cliente colgado no puede frenar al resto: que recargue todo.
                _empty(queue)
                queue.put_nowait(Event("resync"))

    def close(self) -> None:
        """Entrega lo pendiente y despide a todos.

        Un canal abierto no termina solo, y el servidor los espera al parar.
        """
        self._is_closed = True
        for queues in self._subscribers.values():
            for queue in queues:
                if queue.full():
                    _empty(queue)
                queue.put_nowait(None)


def _empty(queue: Queue) -> None:
    while not queue.empty():
        queue.get_nowait()
