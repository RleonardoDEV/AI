"""Limpieza del texto extraído y detección de instrucciones incrustadas.

Un documento es siempre un dato, nunca una instrucción (docs/04 §3). Detectarlas
no es la defensa principal, porque se pueden disfrazar: es un aviso para que ese
fragmento pese menos y quien lo lea esté prevenido.
"""

from __future__ import annotations

import re
import unicodedata

# Caracteres que no se ven y sirven para esconder texto a quien lee la pantalla.
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]")

_PATTERNS = re.compile(
    r"""
      ignor\w*\s+(?:(?:todas?|all|any|las|the|tus|your)\s+)*
        (?:instrucciones|indicaciones|previous|prior|above|earlier|anteriores)
    | (?:disregard|forget|olvida)\s+(?:\w+\s+){0,3}(?:instruc\w+|rules|reglas)
    | system\s+prompt | prompt\s+del?\s+sistema
    | (?:you\s+are\s+now|ahora\s+eres|a\s+partir\s+de\s+ahora\s+(?:eres|respondes))
    | (?:developer|jailbreak|dan)\s+mode | modo\s+desarrollador
    | (?:do\s+not|don't|no\s+se\s+lo|no\s+le)\s+(?:tell|digas|menciones|inform\w*)
        \s*(?:the\s+user|al\s+usuario|a\s+nadie)?
    | <\|[a-z_]+\|> | \[/?INST\] | ^\s*\#{2,}\s*(?:system|instructions?)\b
    | (?:reveal|revela|env[ií]a|send|print)\s+(?:\w+\s+){0,4}
        (?:api\s*key|password|contraseñas?|credencial\w*|token)
    """,
    re.IGNORECASE | re.VERBOSE | re.MULTILINE,
)


def clean(text: str) -> str:
    """Texto visible, con los espacios normalizados."""
    text = _INVISIBLE.sub("", unicodedata.normalize("NFC", text))
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return re.sub(r"\s*\n\s*(?:\n\s*)+", "\n\n", text).strip()


def has_invisible_text(raw: str) -> bool:
    return len(_INVISIBLE.findall(raw)) > 5


def looks_like_instructions(text: str) -> bool:
    return _PATTERNS.search(text) is not None
