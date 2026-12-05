"""Ataque de temporización contra una comparación que termina antes de tiempo.

`a == b` (o un bucle que sale en el primer byte distinto) tarda más cuanto
más largo es el prefijo correcto. Midiendo muchas veces, un atacante adivina
un token o un MAC byte a byte: 16 candidatos por posición en vez de 16^n.

Para que la demo sea reproducible y no dependa de la carga de la máquina, el
"tiempo" se SIMULA: coste fijo + coste por byte comparado + ruido gaussiano.
Es el mismo modelo que se ve al medir de verdad, solo que sin el ruido de
red. Con medidas reales hacen falta muchas más muestras, pero el principio
es idéntico (y se ha explotado a través de Internet: Crosby et al., 2009).

Defensa: `hmac.compare_digest` / `secrets.compare_digest`, que tardan lo
mismo sea cual sea el primer byte distinto.
"""

from __future__ import annotations

import hmac
import random
import statistics

from criptolab.attacks.common import DemoReport

HEX = b"0123456789abcdef"


class LeakyVerifier:
    """Verifica un token secreto devolviendo (aceptado, tiempo_simulado)."""

    def __init__(
        self, token: bytes, rng: random.Random, *, constant_time: bool = False, noise: float = 0.4
    ) -> None:
        self._token = token
        self._rng = rng
        self._constant_time = constant_time
        self._noise = noise
        self.queries = 0

    def check(self, candidate: bytes) -> tuple[bool, float]:
        self.queries += 1
        if self._constant_time:
            ok = hmac.compare_digest(candidate, self._token)
            compared = len(self._token)  # siempre recorre todo
        else:
            compared, ok = 0, len(candidate) == len(self._token)
            for a, b in zip(candidate, self._token, strict=False):
                compared += 1
                if a != b:
                    ok = False
                    break
        elapsed = 10.0 + 1.0 * compared + self._rng.gauss(0, self._noise)
        return ok, elapsed


def timing_attack(verifier: LeakyVerifier, length: int, samples: int = 15) -> bytes:
    """Recupera el token byte a byte; el último se confirma con la propia respuesta.

    El último byte no se puede medir: acierte o falle, la comparación recorre
    el token entero. Pero ya solo quedan 16 candidatos y se prueban todos.
    """
    known = b""
    for position in range(length - 1):
        timings = {}
        for candidate in HEX:
            guess = known + bytes([candidate]) + b"0" * (length - position - 1)
            measures = [verifier.check(guess)[1] for _ in range(samples)]
            timings[candidate] = statistics.median(measures)
        known += bytes([max(timings, key=lambda c: timings[c])])
    for candidate in HEX:
        if verifier.check(known + bytes([candidate]))[0]:
            return known + bytes([candidate])
    return known + HEX[:1]


def demo() -> DemoReport:
    report = DemoReport(
        id="temporizacion",
        title="Ataque de temporización contra una comparación no constante",
        weakness="la comparación sale en el primer byte distinto: el tiempo filtra el prefijo",
        lesson="compara secretos con hmac.compare_digest (tiempo constante)",
    )
    rng = random.Random(2026)
    token = bytes(rng.choice(HEX) for _ in range(12))
    leaky = LeakyVerifier(token, rng)
    report.log("Un servidor comprueba un token de 12 caracteres hexadecimales: 16^12 ≈ 2,8·10^14")
    report.log("combinaciones. Medimos cuánto tarda en rechazar cada intento")
    report.log("(mediana de 15 medidas por candidato).")
    recovered = timing_attack(leaky, len(token))
    accepted, _ = leaky.check(recovered)
    report.log(f"Token recuperado: {recovered.decode()} → ¿aceptado? {accepted}")
    report.log(f"Intentos usados: {leaky.queries} (frente a ~1,4·10^14 de media por fuerza bruta)")
    safe = LeakyVerifier(token, random.Random(7), constant_time=True)
    guessed = timing_attack(safe, len(token))
    report.log(f"Contra compare_digest el mismo ataque obtiene {guessed.decode()}: puro azar.")
    report.success = accepted and guessed != token
    return report
