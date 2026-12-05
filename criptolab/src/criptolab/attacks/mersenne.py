"""Predecir `random` de Python: clonar Mersenne Twister desde 624 salidas.

El módulo `random` usa MT19937: excelente para simulaciones, inútil para
secretos. Su estado son 624 palabras de 32 bits y cada salida es una palabra
del estado "templada" con una función INVERTIBLE. Tras observar 624 salidas
consecutivas de 32 bits, se destemplan, se reconstruye el estado y se
predicen todas las salidas futuras (y, con más trabajo, las pasadas).

Defensa: `secrets` (o `os.urandom`) para tokens, contraseñas, claves, nonces,
identificadores de sesión y cualquier cosa que un atacante no deba adivinar.
"""

from __future__ import annotations

import random
from collections.abc import Sequence

from criptolab.attacks.common import DemoReport
from criptolab.errors import AttackError

STATE_WORDS = 624
_MASK = 0xFFFFFFFF


def temper(y: int) -> int:
    y ^= y >> 11
    y ^= (y << 7) & 0x9D2C5680
    y ^= (y << 15) & 0xEFC60000
    y ^= y >> 18
    return y & _MASK


def _undo_right_shift_xor(y: int, shift: int) -> int:
    x = y
    for _ in range(32 // shift + 1):
        x = y ^ (x >> shift)
    return x & _MASK


def _undo_left_shift_xor_and(y: int, shift: int, mask: int) -> int:
    x = y
    for _ in range(32 // shift + 1):
        x = y ^ ((x << shift) & mask)
    return x & _MASK


def untemper(y: int) -> int:
    """Inversa exacta de `temper`: deshace los cuatro pasos en orden inverso."""
    y = _undo_right_shift_xor(y, 18)
    y = _undo_left_shift_xor_and(y, 15, 0xEFC60000)
    y = _undo_left_shift_xor_and(y, 7, 0x9D2C5680)
    return _undo_right_shift_xor(y, 11)


def clone(outputs: Sequence[int]) -> random.Random:
    """Devuelve un `random.Random` en el mismo estado que el que produjo `outputs`."""
    if len(outputs) < STATE_WORDS:
        raise AttackError(f"hacen falta {STATE_WORDS} salidas de 32 bits consecutivas")
    state = [untemper(y) for y in outputs[-STATE_WORDS:]]
    cloned = random.Random()
    # Índice 624: la próxima llamada regenerará el bloque, como en el original.
    cloned.setstate((3, (*state, STATE_WORDS), None))
    return cloned


def demo() -> DemoReport:
    report = DemoReport(
        id="mersenne",
        title="Predicción de `random` (Mersenne Twister) a partir de sus salidas",
        weakness="tokens de seguridad generados con `random` en vez de `secrets`",
        lesson="usa `secrets.token_urlsafe()` / `secrets.token_bytes()` para todo lo secreto",
    )
    server_rng = random.Random()  # semilla impredecible del sistema operativo
    observed = [server_rng.getrandbits(32) for _ in range(STATE_WORDS)]
    report.log(f"El atacante abre {STATE_WORDS} sesiones y anota cada ID de sesión de 32 bits.")
    cloned = clone(observed)
    report.log("Destempla cada salida y reconstruye el estado interno completo de MT19937.")
    victim_token = server_rng.getrandbits(128)
    predicted = cloned.getrandbits(128)
    report.log(f"Token de restablecimiento de contraseña de la víctima: {victim_token:032x}")
    report.log(f"Token predicho por el atacante:                       {predicted:032x}")
    next_real = [server_rng.random() for _ in range(3)]
    next_pred = [cloned.random() for _ in range(3)]
    report.log(f"Y sigue acertando: random() → {next_real[0]:.6f} = {next_pred[0]:.6f} …")
    report.success = victim_token == predicted and next_real == next_pred
    return report
