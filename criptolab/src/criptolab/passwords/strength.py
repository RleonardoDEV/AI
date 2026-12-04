"""Estimador de fortaleza de contraseñas basado en patrones (inspirado en zxcvbn).

Las reglas clásicas ("una mayúscula, un número y un símbolo") miden mal la
fortaleza: "P@ssw0rd1!" las cumple todas y cae en segundos. Lo que importa es
cuántos intentos necesita un atacante que prueba PRIMERO lo más probable.

El algoritmo (Wheeler, "zxcvbn: Low-Budget Password Strength Estimation",
USENIX Security 2016), simplificado:

1. Busca todos los patrones conocidos dentro de la contraseña: palabras de
   diccionario (también al revés y con sustituciones l33t), secuencias,
   repeticiones, filas del teclado, fechas, años y datos personales.
2. A cada patrón le asigna un número de intentos ("guesses").
3. Con programación dinámica elige la descomposición de la contraseña en
   patrones que MINIMIZA los intentos totales: así razona un atacante.

Los tramos que no encajan con ningún patrón se valoran como fuerza bruta.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
import math
import re
import string
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache

from criptolab.passwords.resources_loader import common_passwords, spanish_words

MAX_ANALYZED_LENGTH = 64
MIN_DICTIONARY_TOKEN = 3
MIN_YEAR_SPACE = 20
_MIN_GUESSES_BEFORE_GROWING_SEQUENCE = 10_000.0
_MIN_SUBMATCH_GUESSES_SINGLE_CHAR = 10.0
_MIN_SUBMATCH_GUESSES_MULTI_CHAR = 50.0
_KEYBOARD_STARTING_POSITIONS = 94
_KEYBOARD_AVERAGE_DEGREE = 4.6

BRUTEFORCE = "fuerza_bruta"
DICTIONARY = "diccionario"
SEQUENCE = "secuencia"
REPEAT = "repeticion"
KEYBOARD = "teclado"
DATE = "fecha"
YEAR = "anio"

COMMON_DICT = "contraseñas comunes"
WORDS_DICT = "palabras"
CONTEXT_DICT = "datos personales"

_L33T: Mapping[str, str] = {
    "4": "a", "@": "a", "8": "b", "(": "c", "{": "c", "[": "c", "<": "c", "3": "e",
    "6": "g", "9": "g", "1": "il", "!": "i", "|": "il", "0": "o", "$": "s", "5": "s",
    "+": "t", "7": "tl", "%": "x", "2": "z",
}  # fmt: skip

_KEYBOARD_ROWS = ("1234567890", "qwertyuiop", "asdfghjklñ", "zxcvbnm")

# (etiqueta, intentos por segundo). Los mismos escenarios que zxcvbn.
SCENARIOS: tuple[tuple[str, float], ...] = (
    ("ataque en línea con límite de intentos (100/hora)", 100 / 3600),
    ("ataque en línea sin límite (10/s)", 10.0),
    ("hash filtrado, KDF lento (10⁴/s)", 1e4),
    ("hash filtrado, hash rápido (10¹⁰/s)", 1e10),
)

LABELS = ("muy débil", "débil", "mejorable", "fuerte", "muy fuerte")


@dataclass(frozen=True, slots=True)
class Match:
    pattern: str
    i: int
    j: int
    token: str = field(repr=False)  # fragmento de la contraseña: nunca en logs
    guesses: float
    explanation: str
    dictionary: str = ""
    rank: int = 0
    l33t: bool = False
    reversed: bool = False
    uppercase: str = ""
    repeat_base_length: int = 0

    @property
    def length(self) -> int:
        return self.j - self.i + 1


@dataclass(frozen=True, slots=True)
class CrackTime:
    scenario: str
    seconds: float

    @property
    def display(self) -> str:
        return format_duration(self.seconds)


@dataclass(frozen=True, slots=True)
class StrengthReport:
    length: int
    guesses: float
    score: int
    sequence: tuple[Match, ...]
    crack_times: tuple[CrackTime, ...]
    warning: str
    suggestions: tuple[str, ...]
    truncated: bool

    @property
    def log10_guesses(self) -> float:
        return math.log10(self.guesses) if self.guesses > 0 else 0.0

    @property
    def bits(self) -> float:
        """Intentos expresados como bits equivalentes (log2)."""
        return math.log2(self.guesses) if self.guesses > 0 else 0.0

    @property
    def label(self) -> str:
        return LABELS[self.score]


# ─── Utilidades ─────────────────────────────────────────────────────────────


def format_duration(seconds: float) -> str:
    if seconds < 1:
        return "menos de un segundo"
    units = (
        ("año", "años", 31_556_952),
        ("mes", "meses", 2_629_746),
        ("día", "días", 86_400),
        ("hora", "horas", 3_600),
        ("minuto", "minutos", 60),
        ("segundo", "segundos", 1),
    )
    if seconds >= 100 * units[0][2]:
        return "siglos"
    for singular, plural, size in units:
        if seconds >= size:
            amount = round(seconds / size)
            return f"{amount} {singular if amount == 1 else plural}"
    return "menos de un segundo"  # pragma: no cover


def _cardinality(token: str) -> int:
    pool = 0
    if any(c in string.ascii_lowercase for c in token):
        pool += 26
    if any(c in string.ascii_uppercase for c in token):
        pool += 26
    if any(c in string.digits for c in token):
        pool += 10
    if any(c in string.punctuation or c == " " for c in token):
        pool += 33
    if any(not c.isascii() for c in token):
        pool += 100
    return max(pool, 10)


def _uppercase_variations(token: str) -> tuple[float, str]:
    if not any(c.isupper() for c in token):
        return 1.0, ""
    letters = [c for c in token if c.isalpha()]
    if token[0].isupper() and not any(c.isupper() for c in token[1:]):
        return 2.0, "primera"
    if all(c.isupper() for c in letters):
        return 2.0, "todas"
    if token[-1].isupper() and not any(c.isupper() for c in token[:-1]):
        return 2.0, "ultima"
    upper = sum(c.isupper() for c in token)
    lower = sum(c.islower() for c in token)
    variations = sum(math.comb(upper + lower, k) for k in range(1, min(upper, lower) + 1))
    return float(max(variations, 1)), "mezcla"


def _unleet_variants(token: str, limit: int = 32) -> list[tuple[str, dict[str, str]]]:
    chars = sorted({c for c in token if c in _L33T})
    if not chars:
        return []
    options = [[(c, letter) for letter in _L33T[c]] for c in chars]
    variants = []
    for combo in itertools.islice(itertools.product(*options), limit):
        mapping = dict(combo)
        variants.append(("".join(mapping.get(c, c) for c in token), mapping))
    return variants


def _l33t_variations(original: str, mapping: Mapping[str, str]) -> float:
    variations = 1.0
    for leet_char, letter in mapping.items():
        subbed = original.count(leet_char)
        unsubbed = original.lower().count(letter)
        if subbed == 0 or unsubbed == 0:
            variations *= 2
        else:
            variations *= sum(
                math.comb(subbed + unsubbed, k) for k in range(1, min(subbed, unsubbed) + 1)
            )
    return variations


# ─── Detectores de patrones ─────────────────────────────────────────────────


Dictionaries = Sequence[tuple[str, Mapping[str, int]]]


@cache
def _default_dictionaries() -> tuple[tuple[str, Mapping[str, int]], ...]:
    words = spanish_words()
    # Las palabras no están ordenadas por frecuencia: cada una "cuesta" lo mismo.
    return ((COMMON_DICT, common_passwords()), (WORDS_DICT, dict.fromkeys(words, len(words))))


def _context_dictionary(user_inputs: Iterable[str]) -> dict[str, int]:
    ranks: dict[str, int] = {}
    for item in user_inputs:
        lowered = item.lower().strip()
        pieces = [lowered, *re.split(r"[^0-9a-zñáéíóúü]+", lowered)]
        for piece in pieces:
            if len(piece) >= MIN_DICTIONARY_TOKEN:
                ranks.setdefault(piece, len(ranks) + 1)
    return ranks


def _dictionary_matches(password: str, dictionaries: Dictionaries) -> Iterator[Match]:
    lowered = password.lower()
    n = len(password)
    max_len = max((len(w) for _, ranks in dictionaries for w in ranks), default=0)
    for i in range(n):
        for j in range(i + MIN_DICTIONARY_TOKEN - 1, min(n, i + max_len)):
            token = password[i : j + 1]
            word = lowered[i : j + 1]
            reversed_word = word[::-1]
            upper_var, upper_kind = _uppercase_variations(token)
            variants = _unleet_variants(word)
            for name, ranks in dictionaries:
                rank = ranks.get(word)
                if rank:
                    label = f"«{name}» (posición {rank})" if name == COMMON_DICT else f"«{name}»"
                    yield Match(
                        DICTIONARY, i, j, token, rank * upper_var, label,
                        dictionary=name, rank=rank, uppercase=upper_kind,
                    )  # fmt: skip
                rank = ranks.get(reversed_word)
                if rank and reversed_word != word:
                    yield Match(
                        DICTIONARY, i, j, token, rank * upper_var * 2,
                        f"«{name}» escrita al revés", dictionary=name, rank=rank,
                        reversed=True, uppercase=upper_kind,
                    )  # fmt: skip
                for unleeted, mapping in variants:
                    rank = ranks.get(unleeted)
                    if rank:
                        guesses = rank * upper_var * _l33t_variations(token, mapping)
                        yield Match(
                            DICTIONARY, i, j, token, guesses,
                            f"«{name}» con sustituciones l33t", dictionary=name, rank=rank,
                            l33t=True, uppercase=upper_kind,
                        )  # fmt: skip
                        break


def _char_class(c: str) -> str:
    if c in string.ascii_lowercase:
        return "minus"
    if c in string.ascii_uppercase:
        return "mayus"
    if c in string.digits:
        return "digito"
    return "otro"


def _sequence_matches(password: str) -> Iterator[Match]:
    n = len(password)
    i = 0
    while i < n - 2:
        cls = _char_class(password[i])
        delta = ord(password[i + 1]) - ord(password[i])
        if cls == "otro" or delta not in (1, -1) or _char_class(password[i + 1]) != cls:
            i += 1
            continue
        j = i + 1
        while (
            j + 1 < n
            and ord(password[j + 1]) - ord(password[j]) == delta
            and _char_class(password[j + 1]) == cls
        ):
            j += 1
        if j - i + 1 >= 3:
            token = password[i : j + 1]
            if token[0] in "aAzZ019":
                base = 4.0
            elif cls == "digito":
                base = 10.0
            else:
                base = 26.0
            if delta < 0:
                base *= 2
            yield Match(SEQUENCE, i, j, token, base * len(token), "secuencia de caracteres")
        i = j


_GREEDY = re.compile(r"(.+)\1+", re.DOTALL)
_LAZY = re.compile(r"(.+?)\1+", re.DOTALL)
_LAZY_ANCHORED = re.compile(r"^(.+?)\1+$", re.DOTALL)


def _repeat_matches(
    password: str, context: Mapping[str, int], reference_year: int
) -> Iterator[Match]:
    position = 0
    while position < len(password):
        greedy = _GREEDY.search(password, position)
        lazy = _LAZY.search(password, position)
        if not greedy or not lazy:
            return
        if len(greedy.group(0)) > len(lazy.group(0)):
            found = greedy
            anchored = _LAZY_ANCHORED.match(found.group(0))
            base = anchored.group(1) if anchored else found.group(1)
        else:
            found = lazy
            base = lazy.group(1)
        count = len(found.group(0)) // len(base)
        base_guesses, _ = _most_guessable(base, context, reference_year)
        yield Match(
            REPEAT, found.start(), found.end() - 1, found.group(0), base_guesses * count,
            f"repetición ×{count}", repeat_base_length=len(base),
        )  # fmt: skip
        position = found.end()


def _keyboard_matches(password: str) -> Iterator[Match]:
    lowered = password.lower()
    n = len(lowered)
    rows = [*_KEYBOARD_ROWS, *(row[::-1] for row in _KEYBOARD_ROWS)]
    for i in range(n):
        best_j = -1
        for row in rows:
            j = i
            while j < n and lowered[i : j + 1] in row:
                j += 1
            best_j = max(best_j, j - 1)
        if best_j - i + 1 >= 4:
            length = best_j - i + 1
            guesses = (length - 1) * _KEYBOARD_STARTING_POSITIONS * _KEYBOARD_AVERAGE_DEGREE
            yield Match(KEYBOARD, i, best_j, password[i : best_j + 1], guesses, "fila del teclado")


def _year_space(year: int, reference_year: int) -> int:
    return max(abs(year - reference_year), MIN_YEAR_SPACE)


def _expand_year(year: int, digits: int) -> int:
    if digits == 2:
        return 1900 + year if year > 50 else 2000 + year
    return year


def _valid_date(day: int, month: int, year: int) -> bool:
    return 1 <= month <= 12 and 1 <= day <= 31 and 1000 <= year <= 2050


_DATE_SPLITS: Mapping[int, tuple[tuple[tuple[str, int], ...], ...]] = {
    8: (
        (("d", 2), ("m", 2), ("y", 4)),
        (("y", 4), ("m", 2), ("d", 2)),
        (("m", 2), ("d", 2), ("y", 4)),
    ),
    6: (
        (("d", 2), ("m", 2), ("y", 2)),
        (("y", 2), ("m", 2), ("d", 2)),
        (("m", 2), ("d", 2), ("y", 2)),
    ),
}
_DATE_WITH_SEPARATOR = re.compile(r"(\d{1,4})([\s/\\_.-])(\d{1,2})\2(\d{1,4})")
_YEAR = re.compile(r"(?:19|20)\d\d")


def _date_matches(password: str, reference_year: int) -> Iterator[Match]:
    for found in _YEAR.finditer(password):
        year = int(found.group(0))
        yield Match(
            YEAR, found.start(), found.end() - 1, found.group(0),
            float(_year_space(year, reference_year)), "año",
        )  # fmt: skip

    n = len(password)
    for length, splits in _DATE_SPLITS.items():
        for i in range(n - length + 1):
            token = password[i : i + length]
            if not token.isdigit():
                continue
            for split in splits:
                values: dict[str, int] = {}
                offset = 0
                for name, size in split:
                    values[name] = int(token[offset : offset + size])
                    offset += size
                year = _expand_year(values["y"], 2 if length == 6 else 4)
                if _valid_date(values["d"], values["m"], year):
                    guesses = 365.0 * _year_space(year, reference_year)
                    yield Match(DATE, i, i + length - 1, token, guesses, "fecha")
                    break

    for found in _DATE_WITH_SEPARATOR.finditer(password):
        first, second, third = int(found.group(1)), int(found.group(3)), int(found.group(4))
        candidates: list[tuple[int, int, int]] = []
        if len(found.group(1)) == 4:
            candidates.append((third, second, first))  # A-M-D
        else:
            digits = len(found.group(4))
            if digits in (2, 4):
                candidates.append((first, second, _expand_year(third, digits)))  # D/M/A
                candidates.append((second, first, _expand_year(third, digits)))  # M/D/A
        for day, month, year in candidates:
            if _valid_date(day, month, year):
                guesses = 365.0 * _year_space(year, reference_year) * 4  # 4 separadores
                yield Match(
                    DATE, found.start(), found.end() - 1, found.group(0), guesses,
                    "fecha con separadores",
                )  # fmt: skip
                break


def _all_matches(password: str, context: Mapping[str, int], reference_year: int) -> list[Match]:
    dictionaries = [*_default_dictionaries(), (CONTEXT_DICT, context)]
    matches = [
        *_dictionary_matches(password, dictionaries),
        *_sequence_matches(password),
        *_repeat_matches(password, context, reference_year),
        *_keyboard_matches(password),
        *_date_matches(password, reference_year),
    ]
    n = len(password)
    adjusted = []
    for m in matches:
        if m.length < n:  # un submatch nunca cuesta menos que unos pocos intentos
            floor = (
                _MIN_SUBMATCH_GUESSES_SINGLE_CHAR
                if m.length == 1
                else _MIN_SUBMATCH_GUESSES_MULTI_CHAR
            )
            if m.guesses < floor:
                m = dataclasses.replace(m, guesses=floor)
        adjusted.append(m)
    return adjusted


def _bruteforce(password: str, i: int, j: int) -> Match:
    token = password[i : j + 1]
    guesses = float(_cardinality(token)) ** len(token)
    floor = (
        _MIN_SUBMATCH_GUESSES_SINGLE_CHAR + 1
        if len(token) == 1
        else _MIN_SUBMATCH_GUESSES_MULTI_CHAR + 1
    )
    return Match(BRUTEFORCE, i, j, token, max(guesses, floor), "sin patrón (fuerza bruta)")


# ─── Programación dinámica ──────────────────────────────────────────────────


def _most_guessable(
    password: str, context: Mapping[str, int], reference_year: int
) -> tuple[float, list[Match]]:
    """Descomposición que minimiza intentos: l! · Π intentos + D^(l-1) (zxcvbn)."""
    n = len(password)
    if n == 0:
        return 1.0, []
    by_end: list[list[Match]] = [[] for _ in range(n)]
    for m in _all_matches(password, context, reference_year):
        by_end[m.j].append(m)

    best_g: list[dict[int, float]] = [{} for _ in range(n)]
    best_pi: list[dict[int, float]] = [{} for _ in range(n)]
    best_m: list[dict[int, Match]] = [{} for _ in range(n)]

    def update(m: Match, count: int) -> None:
        k = m.j
        pi = m.guesses if count == 1 else best_pi[m.i - 1][count - 1] * m.guesses
        g = math.factorial(count) * pi + _MIN_GUESSES_BEFORE_GROWING_SEQUENCE ** (count - 1)
        for other_count, other_g in best_g[k].items():
            if other_count <= count and other_g <= g:
                return
        best_g[k][count], best_pi[k][count], best_m[k][count] = g, pi, m

    for k in range(n):
        for m in by_end[k]:
            if m.i == 0:
                update(m, 1)
            else:
                for count in list(best_pi[m.i - 1]):
                    update(m, count + 1)
        update(_bruteforce(password, 0, k), 1)
        for i in range(1, k + 1):
            brute = _bruteforce(password, i, k)
            for count, last in list(best_m[i - 1].items()):
                if last.pattern != BRUTEFORCE:  # nunca dos tramos de fuerza bruta seguidos
                    update(brute, count + 1)

    count, guesses = min(best_g[n - 1].items(), key=lambda item: item[1])
    sequence: list[Match] = []
    k = n - 1
    while k >= 0:
        m = best_m[k][count]
        sequence.append(m)
        k, count = m.i - 1, count - 1
    sequence.reverse()
    return guesses, sequence


# ─── Puntuación y consejos ──────────────────────────────────────────────────


def _score(guesses: float) -> int:
    delta = 5
    for score, threshold in enumerate((1e3, 1e6, 1e8, 1e10)):
        if guesses < threshold + delta:
            return score
    return 4


def _feedback(score: int, sequence: Sequence[Match], length: int) -> tuple[str, tuple[str, ...]]:
    suggestions: list[str] = []
    if length < 15:
        suggestions.append(
            "Alárgala: NIST SP 800-63B-4 exige al menos 15 caracteres cuando la "
            "contraseña es el único factor de autenticación (8 si hay MFA)."
        )
    if score > 2:
        return "", tuple(suggestions)
    suggestions.append(
        "Usa una frase de varias palabras al azar (criptolab contrasena generar --frase)."
    )
    meaningful = [m for m in sequence if m.pattern != BRUTEFORCE]
    if not meaningful:
        return "Es demasiado corta o sencilla.", tuple(suggestions)

    longest = max(meaningful, key=lambda m: m.length)
    warning = ""
    if longest.pattern == DICTIONARY:
        if longest.dictionary == COMMON_DICT:
            if len(sequence) > 1:
                warning = "Se parece a una contraseña muy común."
            elif longest.rank <= 10:
                warning = "Es una de las 10 contraseñas más usadas."
            elif longest.rank <= 100:
                warning = "Es una de las 100 contraseñas más usadas."
            else:
                warning = "Es una contraseña muy común."
        elif longest.dictionary == CONTEXT_DICT:
            warning = "Contiene datos personales que un atacante probaría primero."
        elif len(sequence) == 1:
            warning = "Una palabra suelta del diccionario es fácil de adivinar."
        else:
            warning = "Las palabras del diccionario son fáciles de adivinar."
        if longest.uppercase == "primera":
            suggestions.append("Poner la primera letra en mayúscula apenas ayuda.")
        elif longest.uppercase == "todas":
            suggestions.append("Todo en mayúsculas es casi tan fácil como todo en minúsculas.")
        if longest.reversed:
            suggestions.append("Escribir una palabra al revés apenas la hace más difícil.")
        if longest.l33t:
            suggestions.append("Las sustituciones predecibles como '@' por 'a' apenas ayudan.")
    elif longest.pattern == SEQUENCE:
        warning = "Las secuencias como 'abc' o '6543' son fáciles de adivinar."
    elif longest.pattern == REPEAT:
        warning = (
            "Las repeticiones como 'aaa' son fáciles de adivinar."
            if longest.repeat_base_length == 1
            else "Repetir un bloque ('abcabcabc') apenas es más difícil que el bloque solo."
        )
    elif longest.pattern == KEYBOARD:
        warning = "Las filas del teclado como 'qwerty' o 'asdf' son fáciles de adivinar."
    elif longest.pattern in (DATE, YEAR):
        warning = "Las fechas y los años son fáciles de adivinar, sobre todo si son tuyos."
    return warning, tuple(suggestions)


def estimate(
    password: str,
    user_inputs: Sequence[str] = (),
    *,
    reference_year: int | None = None,
) -> StrengthReport:
    """Estima cuántos intentos necesitaría un atacante y explica por qué.

    `user_inputs`: datos del usuario (nombre, correo, nombre del servicio...)
    que un atacante dirigido probaría primero.
    """
    year = reference_year if reference_year is not None else dt.date.today().year
    analyzed = password[:MAX_ANALYZED_LENGTH]
    context = _context_dictionary(user_inputs)
    guesses, sequence = _most_guessable(analyzed, context, year)
    score = _score(guesses)
    warning, suggestions = _feedback(score, sequence, len(password))
    crack_times = tuple(CrackTime(label, guesses / rate) for label, rate in SCENARIOS)
    return StrengthReport(
        length=len(password),
        guesses=guesses,
        score=score,
        sequence=tuple(sequence),
        crack_times=crack_times,
        warning=warning,
        suggestions=suggestions,
        truncated=len(password) > MAX_ANALYZED_LENGTH,
    )


@dataclass(frozen=True, slots=True)
class PolicyResult:
    ok: bool
    problems: tuple[str, ...]


def check_policy(
    password: str,
    *,
    multi_factor: bool = False,
    user_inputs: Sequence[str] = (),
    blocklist: Mapping[str, int] | None = None,
) -> PolicyResult:
    """Política de NIST SP 800-63B-4 §3.1.1.2: longitud mínima y lista de bloqueo.

    A propósito NO exige mezclar tipos de caracteres ni cambios periódicos: la
    norma lo prohíbe expresamente ("SHALL NOT impose other composition rules").
    """
    problems: list[str] = []
    minimum = 8 if multi_factor else 15
    if len(password) < minimum:
        problems.append(f"tiene {len(password)} caracteres; el mínimo es {minimum}")
    lowered = password.lower()
    lists: list[tuple[str, Mapping[str, int]]] = [
        ("contraseñas comunes", blocklist if blocklist is not None else common_passwords()),
        ("palabras del diccionario", dict.fromkeys(spanish_words(), 1)),
        ("datos personales", _context_dictionary(user_inputs)),
    ]
    for name, entries in lists:
        if lowered in entries:
            problems.append(f"está en la lista de bloqueo ({name})")
    return PolicyResult(ok=not problems, problems=tuple(problems))
