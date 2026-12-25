"""Enterarse de que el servidor va a parar mientras todavía hay conexiones abiertas.

El cierre de la aplicación (`lifespan`) llega tarde para eso: uvicorn lo ejecuta cuando ya no
queda ninguna conexión, y las de los avisos en directo no terminan solas. Sin esto, cada parada
o reinicio tarda lo que dure el plazo de espera y corta a medias a quien esté conectado.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import threading
from collections.abc import Callable, Iterator
from types import FrameType


@contextlib.contextmanager
def on_stop_signal(run: Callable[[], None]) -> Iterator[None]:
    """Mientras dure el bloque, `run` se ejecuta en cuanto se pide parar.

    Se añade a lo que ya hiciera el servidor con la señal, no lo sustituye. Si no hay nada que
    la atienda, o no es el hilo principal, se deja todo como está.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    loop = asyncio.get_running_loop()
    replaced: dict[signal.Signals, Callable[[int, FrameType | None], object]] = {}

    def handle(number: int, frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(run)
        replaced[signal.Signals(number)](number, frame)

    for number in (signal.SIGINT, signal.SIGTERM):
        current = signal.getsignal(number)
        if callable(current):
            replaced[number] = current
            signal.signal(number, handle)
    try:
        yield
    finally:
        for number, previous in replaced.items():
            signal.signal(number, previous)
