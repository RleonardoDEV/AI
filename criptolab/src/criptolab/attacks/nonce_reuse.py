"""Reutilización de nonce en cifrados de flujo (AES-CTR, ChaCha20, AES-GCM).

Un cifrado de flujo genera un flujo de clave KS(clave, nonce) y hace C = P ⊕ KS.
Si dos mensajes usan la misma clave Y el mismo nonce:

    C1 ⊕ C2 = (P1 ⊕ KS) ⊕ (P2 ⊕ KS) = P1 ⊕ P2

El flujo de clave desaparece. Con un texto claro conocido se obtiene el otro
al instante; con muchos mensajes, ni siquiera eso hace falta: cada columna es
un XOR de un solo byte que se rompe por estadística del idioma (el
"many-time pad" que rompió el proyecto VENONA). En AES-GCM, además, repetir
nonce filtra la clave de autenticación y permite falsificar mensajes.
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence

from criptolab.attacks.common import DemoReport, ctr_keystream_xor, xor
from criptolab.classical.languages import ES

PROVERBS = [
    "Mas vale pajaro en mano que ciento volando",
    "A quien madruga Dios le ayuda",
    "No por mucho madrugar amanece mas temprano",
    "En boca cerrada no entran moscas",
    "Camaron que se duerme se lo lleva la corriente",
    "Dime con quien andas y te dire quien eres",
    "Ojos que no ven corazon que no siente",
    "Perro ladrador poco mordedor",
    "A buen entendedor pocas palabras bastan",
    "Cria cuervos y te sacaran los ojos",
    "Al mal tiempo buena cara",
    "El que la sigue la consigue",
    "Mas vale tarde que nunca",
    "Donde fueres haz lo que vieres",
    "No hay mal que por bien no venga",
    "Quien siembra vientos recoge tempestades",
    "Agua que no has de beber dejala correr",
    "Cuando el rio suena agua lleva",
    "De tal palo tal astilla",
    "Mas sabe el diablo por viejo que por diablo",
    "El que mucho abarca poco aprieta",
    "Zapatero a tus zapatos",
    "Hablando del rey de Roma por la puerta asoma",
    "Cada loco con su tema",
    "A caballo regalado no le mires el diente",
]


def _char_log_probabilities(first_column: bool) -> list[float]:
    """Modelo muy simple de texto en español (ASCII) para puntuar candidatos."""
    probs = [1e-9] * 256
    for code in range(32, 127):
        probs[code] = 1e-5
    lower_weight, upper_weight = (0.25, 0.7) if first_column else (0.79, 0.02)
    for letter, freq in ES.frequencies.items():
        if letter.isascii():
            probs[ord(letter.lower())] = lower_weight * freq
            probs[ord(letter)] = upper_weight * freq
    if not first_column:
        probs[ord(" ")] = 0.17
    for punctuation in ".,;:":
        probs[ord(punctuation)] = 0.003
    return [math.log(p) for p in probs]


_SCORES = (_char_log_probabilities(False), _char_log_probabilities(True))


def recover_with_known_plaintext(c1: bytes, c2: bytes, p1: bytes) -> bytes:
    """P2 = C1 ⊕ C2 ⊕ P1 (hasta la longitud común)."""
    return xor(xor(c1, c2), p1)


def break_fixed_nonce(ciphertexts: Sequence[bytes]) -> bytes:
    """Recupera el flujo de clave columna a columna maximizando la verosimilitud del texto."""
    longest = max(len(c) for c in ciphertexts)
    keystream = bytearray()
    for column in range(longest):
        values = [c[column] for c in ciphertexts if len(c) > column]
        table = _SCORES[1] if column == 0 else _SCORES[0]
        best = max(range(256), key=lambda k: sum(table[v ^ k] for v in values))
        keystream.append(best)
    return bytes(keystream)


def demo() -> DemoReport:
    report = DemoReport(
        id="reuso-nonce",
        title="Reutilización de nonce en AES-CTR (many-time pad)",
        weakness="varios mensajes cifrados con la misma clave y el mismo nonce",
        lesson="nonce único por mensaje y clave (contador o aleatorio de 192 bits con XChaCha20)",
    )
    key, nonce = os.urandom(16), os.urandom(16)
    plaintexts = [p.encode() for p in PROVERBS]
    ciphertexts = [ctr_keystream_xor(key, nonce, p) for p in plaintexts]
    report.log(f"Se interceptan {len(ciphertexts)} mensajes cifrados con la MISMA clave y nonce.")
    report.log("")
    report.log("1) Con un solo texto claro conocido (el primero), el segundo sale gratis:")
    second = recover_with_known_plaintext(ciphertexts[0], ciphertexts[1], plaintexts[0])
    report.log(f"   C1 ⊕ C2 ⊕ P1 = {second.decode()!r}")
    report.log("")
    report.log("2) Sin conocer nada: cada columna es un XOR de un byte; se elige el byte")
    report.log("   que hace que esa columna parezca más español.")
    keystream = break_fixed_nonce(ciphertexts)
    recovered = [xor(c, keystream) for c in ciphertexts]
    correct = sum(
        a == b
        for p, r in zip(plaintexts, recovered, strict=True)
        for a, b in zip(p, r, strict=True)
    )
    total = sum(len(p) for p in plaintexts)
    for text in recovered[:5]:
        report.log(f"   {text.decode(errors='replace')}")
    report.log("   …")
    accuracy = correct / total
    report.log(f"   Caracteres correctos: {correct}/{total} ({accuracy:.1%}).")
    report.log("   Los fallos se concentran al final, donde quedan pocos mensajes por columna.")
    report.success = second == plaintexts[1][: len(second)] and accuracy > 0.9
    return report
