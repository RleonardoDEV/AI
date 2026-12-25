"""Lectura de un acta sin proveedor de IA y sin que nada salga del servidor.

Reconoce las formas en que se escribe un acta: apartados con su título, viñetas, tablas
de acciones, transcripciones y frases del tipo «Marta enviará…», «se acuerda que…» o
«falta decidir…». Es prudente a propósito: lo que no encaja se queda sin proponer, y quien
la usa tiene el acta delante y confirma cada punto.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto

from app.assistant import spanish
from app.assistant.minutes import Board, Passage, Point, PointKind, find_person, flat, headline
from app.assistant.verbs import infinitive, infinitives, is_future
from app.intelligence.rag.search import normalize, terms
from app.schemas.domain import Level, TaskRow, TaskStatus


class Topic(Enum):
    """De qué es el apartado: dice qué son sus viñetas cuando ellas no lo dicen."""

    ACTIONS = auto()
    AGREEMENTS = auto()
    DECISIONS = auto()
    RISKS = auto()
    ISSUES = auto()
    CHANGES = auto()
    IGNORED = auto()
    OTHER = auto()


_TOPICS = tuple(
    (topic, re.compile(rf"^\W*(?:\d+(?:\.\d+)*[.)]?\s*)?(?:{pattern})\b"))
    for topic, pattern in (
        (Topic.IGNORED, r"asist\w+|convoca\w+|orden del dia|agenda|(?:proxima|siguiente) reunion"),
        (
            Topic.ACTIONS,
            r"acciones|tareas|(?:proximos|siguientes) pasos|compromisos|pendientes|"
            r"plan de accion|(?:temas|asuntos|puntos) pendientes|to.?dos?|que hay que hacer",
        ),
        (Topic.DECISIONS, r"decisiones"),
        (Topic.AGREEMENTS, r"acuerdos|conclusiones"),
        (Topic.RISKS, r"riesgos"),
        (Topic.ISSUES, r"incidencias|problemas|bloqueos|impedimentos"),
        (Topic.CHANGES, r"cambios|peticiones|solicitudes"),
    )
)


@dataclass(frozen=True, slots=True)
class Sentence:
    raw: str
    # Sin acentos y en minúsculas, con las mismas posiciones.
    plain: str
    # Como está en el acta: lo que se cita.
    quote: str
    locator: str
    section: str
    topic: Topic
    # Viñeta, fila o párrafo suelto de un apartado: dice una sola cosa.
    is_item: bool
    is_suspicious: bool = False
    # Quien habla: «Marta: …».
    speaker: str = ""

    def cut(self, start: int, end: int | None = None) -> Sentence:
        """El trozo indicado, sin espacios ni signos sueltos alrededor."""
        end = len(self.raw) if end is None else end
        while start < end and self.raw[start] in " ,;:–—-\t":
            start += 1
        while end > start and self.raw[end - 1] in " ,;\t":
            end -= 1
        return replace(self, raw=self.raw[start:end], plain=self.plain[start:end])


# ── Del texto a las frases ──────────────────────────────────────────────────
_MARK = re.compile(
    r"\s*(?P<bullet>[-*•▪◦·‣–—]|\d{1,2}(?:\.\d{1,2})+[.)]?|\d{1,2}[.)]|[a-z]\))?\s+"
    r"(?P<box>\[[ xX✓]?\]|[☐☑✔✓✅])?\s*"
)
_RULE = re.compile(r"^[\s|:+=_*-]+$")
_SENTENCE = re.compile(r"(?<=[.!?;])\s+(?=[\"«“¿¡(]?[A-ZÁÉÍÓÚÑ0-9])")
_ABBREVIATION = re.compile(r"\b(?:sr|sra|srta|d|dª|dr|dra|ud|uds|aprox|pag|num|ref|art|ej|vs)\.$")
# Datos de la misma acción que se escriben como otra frase.
_DETAIL = re.compile(
    r"(?:^|[.;]\s+)(?:responsables?|encargad[oa]s?|fecha|plazo|limite)[^.:]{0,20}:"
)


@dataclass(frozen=True, slots=True)
class _Block:
    text: str
    is_item: bool
    after_blank: bool
    is_done: bool = False


def _topic(title: str) -> Topic:
    plain = flat(title.strip("«»"))
    return next((topic for topic, pattern in _TOPICS if pattern.search(plain)), Topic.OTHER)


def _is_heading(line: str) -> bool:
    """«Acuerdos», «Riesgos:» o «SITUACIÓN ACTUAL» en una línea suelta."""
    text = line.strip().strip("*_")
    if len(text) > 70 or text.endswith((".", ";", ",")) or "|" in text:
        return False
    if text.endswith(":"):
        return len(text.split()) <= 8 and not _NOISE.match(flat(text))
    is_loud = text == text.upper() and sum(c.isalpha() for c in text) > 3
    return len(text.split()) <= 5 and (is_loud or _topic(text) is not Topic.OTHER)


def _continues(previous: str, line: str) -> bool:
    """Un PDF parte las frases donde acaba la línea."""
    if previous.rstrip().endswith((".", ":", ";", "!", "?")) or _is_heading(line):
        return False
    return line[:1].islower() or len(previous) >= 60


def _blocks(text: str) -> Iterator[_Block]:
    current: _Block | None = None
    blank = True
    for line in text.splitlines():
        if not line.strip():
            blank = True
            continue
        mark = _MARK.match(f" {line}")
        marked = mark is not None and bool(mark["bullet"] or mark["box"])
        content = f" {line}"[mark.end() :].strip() if mark and marked else line.strip()
        may_follow = current is not None and not blank and not marked and "|" not in line
        if current and may_follow and (not current.text or _continues(current.text, content)):
            current = replace(current, text=f"{current.text} {content}".strip())
            continue
        if current:
            yield current
        box = mark["box"] if mark else None
        done = bool(box) and box not in ("[ ]", "[]", "☐")
        current, blank = _Block(content, marked, blank, done), False
    if current:
        yield current


def _pieces(text: str) -> Iterator[str]:
    pending = ""
    for piece in _SENTENCE.split(text):
        pending = f"{pending} {piece}" if pending else piece
        if _ABBREVIATION.search(flat(pending)):
            continue
        yield pending
        pending = ""
    if pending:
        yield pending


def _split(block: _Block) -> list[str]:
    # Una fila de tabla y una acción con sus datos se leen enteras.
    if "|" in block.text or (block.is_item and _DETAIL.search(flat(block.text))):
        return [block.text]
    return list(_pieces(block.text))


_TIMED_SPEAKER = re.compile(
    r"^(?:\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s+)?([A-ZÁÉÍÓÚÑ][^\d:|]{2,50}?)\s+"
    r"[\[(]?\d{1,2}:\d{2}(?::\d{2})?[\])]?$"
)


def sentences(passages: Sequence[Passage]) -> Iterator[Sentence]:
    place, section, topic, speaker = "", "", Topic.OTHER, ""
    for passage in passages:
        if passage.locator != place:
            place = passage.locator
            # Un apartado puede seguir en la página siguiente.
            if not place.startswith("página"):
                section = place.strip("«»") if place.startswith("«") else ""
                topic, speaker = _topic(section), ""
        for block in _blocks(passage.text):
            text = block.text
            if _RULE.match(text) or block.is_done:
                continue
            if turn := _TIMED_SPEAKER.match(text):
                speaker = turn[1].strip()
                continue
            # Los puntos numerados de un orden del día no son apartados.
            is_agenda = topic is Topic.IGNORED and block.is_item and not block.after_blank
            if _is_heading(text) and not is_agenda:
                section, speaker = text.strip("*_ ").rstrip(":"), ""
                topic = _topic(section)
                continue
            own = topic
            lead = re.match(r"([^:.|]{4,30}):\s+(?=\S)", text)
            if lead and len(lead[1].split()) <= 3 and _topic(lead[1]) is not Topic.OTHER:
                # «Próximos pasos: Leo llamará al banco.»
                own, text = _topic(lead[1]), text[lead.end() :]
            pieces = _split(replace(block, text=text))
            alone = own not in (Topic.OTHER, Topic.IGNORED) and len(pieces) == 1
            for piece in pieces:
                yield Sentence(
                    raw=piece,
                    plain=flat(piece),
                    quote=" ".join(piece.split()),
                    locator=place if place.startswith("página") or not section else f"«{section}»",
                    section=section,
                    topic=own,
                    is_item=block.is_item or alone or "|" in piece,
                    is_suspicious=passage.is_suspicious,
                    speaker=speaker,
                )


# ── Quién ───────────────────────────────────────────────────────────────────
_NAME = r"[A-ZÁÉÍÓÚÑ][\wáéíóúñ&.-]*(?: (?:de |del |y )?[A-ZÁÉÍÓÚÑ][\wáéíóúñ&.-]*){0,4}"
_TURN = re.compile(rf"^\W*(?:\[?\d{{1,2}}:\d{{2}}(?::\d{{2}})?\]?\s*)?({_NAME})\s*:\s+(?=\S)")
_AND = re.compile(r"\s*(?:,|/|&|,?\s[ye]\s)\s*")


@dataclass(frozen=True, slots=True)
class Mention:
    start: int
    end: int
    # Como está escrito.
    text: str


class _People:
    def __init__(self, names: Sequence[str]) -> None:
        self.names = names
        full = [normalize(n) for n in names]
        first = [n.split()[0] for n in full if n.split()]
        options = sorted({*full, *first}, key=len, reverse=True)
        body = "|".join(re.escape(o) for o in options if len(o) > 2)
        self._pattern = re.compile(rf"(?<!\w)@?({body})(?!\w)") if body else None

    def find(self, sentence: Sentence) -> list[Mention]:
        if self._pattern is None:
            return []
        # Un nombre propio va en mayúscula: «la rosa de los vientos» no es Rosa.
        return [
            Mention(m.start(), m.end(), sentence.raw[m.start(1) : m.end(1)])
            for m in self._pattern.finditer(sentence.plain)
            if sentence.raw[m.start(1)].isupper()
        ]

    def is_known(self, text: str) -> bool:
        return bool(find_person(text, self.names))


# Quien no está en el equipo pero también se compromete a cosas.
_ACTOR = re.compile(
    r"\W*(?:(?:el|la|los|las|nuestr[oa]) )?(?:cliente|proveedor\w*|direccion|compras|legal|"
    r"juridico|asesoria|comite|fabricante|contrata|constructora|instaladora|consultora|"
    r"departamento|area|responsables?|usuarios clave|integrador|banco|ayuntamiento)\b"
)
_TEAM = re.compile(
    r"\W*(?:(?:todo )?el (?:resto del )?equipo(?: tecnico| de [\w]+)?|nosotros|todos)\s+(?:se\s+)?"
)

# ── Cuándo ──────────────────────────────────────────────────────────────────
_LEAD_IN = re.compile(
    r"(?<!\w)(?:[(–—-]\s*)?(?:"
    r"(?:antes|no mas tarde) del?|para(?: la semana del?| el dia| el| la)?|hasta(?: el)?|"
    r"como (?:muy tarde|maximo|limite)(?: el| para el)?|a mas tardar(?: el)?|"
    r"(?:con |y )?(?:fecha(?: limite| tope| de entrega| prevista)?|plazo|limite|vencimiento)"
    r"\s*:?\s*(?:del?|para el|hasta el|el)?|"
    r"(?:durante |en )?la semana del?|el dia|el|a|en|del?)\s*$"
)
# «Antes del 11» es un plazo; «el 11» puede ser el día de lo que se decide.
_DEADLINE = re.compile(r"\W*(?:antes|no mas|para|hasta|como|a mas|con |y |fecha|plazo|limite)")
# «A partir del 11» dice cuándo empieza, no cuándo tiene que estar.
_NOT_DUE = re.compile(
    r"(?:a partir|desde|despues|reunion|enviad[oa]|recibid[oa]|acordad[oa])\b[^,.]*$"
)


def _when(sentence: Sentence, held_on: dt.date) -> tuple[int, int] | None:
    """Dónde se dice el plazo, con la preposición que lo acompaña."""
    spans = [(s, e) for s, e, _ in spanish.dated(sentence.plain, held_on)]
    spans = spans or [m.span() for m in spanish.VAGUE.finditer(sentence.plain)]
    for start, end in reversed(spans):
        before = sentence.plain[:start]
        if _NOT_DUE.search(before[-40:]):
            continue
        lead = _LEAD_IN.search(before)
        return (lead.start() if lead else start), end
    return None


def _without(sentence: Sentence, span: tuple[int, int] | None) -> str:
    """El texto sin el plazo, que va en su propio campo."""
    start, end = span or (len(sentence.raw), len(sentence.raw))
    text = f"{sentence.raw[:start]} {sentence.raw[end:]}"
    text = re.sub(r"\(\s*[,;–—-]?\s*\)|\[\s*\]", " ", text)
    if text.count("(") != text.count(")"):
        text = re.sub(r"[()]", " ", text)
    text = re.sub(r"\s+([,.;:)])", r"\1", text)
    text = re.sub(r"[,;(–—-]+\s*(?=[,;.)]|$)", "", text.strip())
    # Quitar el plazo del final puede dejar colgando lo que lo unía.
    return re.sub(r"\s+(?:y|e|o|para|antes|de|del|el|la|a|en)\s*\.?$", "", text)


# ── Qué se dice ─────────────────────────────────────────────────────────────
_NOISE = re.compile(
    r"^\W*(?:(?:la |nuestra )?(?:proxima|siguiente) (?:reunion|sesion|cita)|asist\w+|"
    r"(?:proyecto|lugar|hora|fecha|duracion|cliente|asunto|redacta\w*)\s*:|reunion del?|"
    r"orden del dia|convoca\w+|excusan?|ausentes|sin mas asuntos|un saludo|saludos|"
    r"se (?:cierra|levanta|abre|inicia) la (?:reunion|sesion)|buen[oa]s|estimad\w+|hola|gracias)\b"
)
# «Marta explica que el proveedor enviará…»: lo que importa va detrás.
_REPORTED = re.compile(
    r"^[^.]{0,60}?\b(?:coment|explic|inform|indic|señal|senal|avis|recuerd|record|confirm|aclar|"
    r"dic|dij|anad|apunt|menciona|cuenta|conto|resalt|subray)\w*\s+(?:a \w+ )?(?:de )?que\s+"
)
_ASKED = re.compile(r"\b(?:pide|piden|pidio|solicita\w*|encarga\w*|encargo|asigna\w*)\s+a\s+$")
_LABEL = re.compile(
    r"^\W*(?:accion|tarea|pendiente|to.?do|compromiso|(?:siguiente|proximo) paso)"
    r"(?:\s*n?[ºo.]?\s*\d+)?\s*[:–—-]\s*"
)
_TAKES = re.compile(
    r"^\W*(?:,[^,]{0,40},)?\s*(?:tambien |ya |que )?(?:"
    r"(?:se|me) (?:encarg|ocup|responsabiliz)\w+ de(?=l?\b)|(?:se|me) compromet\w+ (?:a|en)|"
    r"qued\w+ (?:encargad|responsable)\w* de(?=l?\b)|teng\w+ que|tiene\w* que|tendra\w* que|deb\w+|"
    r"ha\w* de|voy a|va\w* a|asum\w+|lider\w+|se qued\w+ con)\s+"
)
_NEEDED = re.compile(
    r"^\W*(?:hay que|habra que|es (?:necesario|preciso|importante)|se (?:necesita|tiene que|debe)|"
    r"toca|faltan?(?: por)?|quedan?(?: pendientes?)?(?: de| por)?|pendiente(?: de)?|necesitamos|"
    r"tenemos que|debemos|vamos a|deberiamos)\s+(?=\w+(?:ar|er|ir)(?:l[aeo]s?|se)?\b)"
)
_RESPONSIBLE = re.compile(
    r"\(?\b(?:responsables?|asignad[oa] a|a cargo de|encargad[oa]s?|lo (?:lleva|hace))\s*:?\s*$"
)
_FILLER = re.compile(
    r"^\W*(?:(?:vale|ok|si|perfecto|de acuerdo|bien|claro|genial|venga|yo|ya|entonces|pues|"
    r"tambien|ademas|luego)\b\W*)+"
)
_REQUEST = re.compile(
    r"^\W*,?\s*(?:¿|por favor,?)?\s*(?:puedes|podrias|podeis|te (?:encargas|ocupas) de|"
    r"necesito que)\s+"
)
_REMARK = re.compile(r"^\W*(?:importante|nota|ojo|atencion|aviso|urgente|recordatorio)\s*:\s*")
# Palabras con mayúscula por empezar la frase, no por ser el nombre de una empresa.
_NOT_NAMES = frozenset(
    """ambos alguien ayer cada cuando despues ellos entonces esa ese esta este estos hoy luego
    manana mientras nadie nos os quien si tambien todo todos usted yo""".split()  # noqa: SIM905
)
_NOT = re.compile(r"\b(?:no|sin|ni|casi|cuando|si|hasta que|falta\w*)\b")
# A partir de aquí la frase habla ya de otra cosa.
_ASIDE = re.compile(r"\b(?:porque|aunque|pero|mientras|salvo)\b|[.;]")

_STATES = (
    (
        TaskStatus.DONE,
        r"\b(?:esta\w*|queda\w*|ha\w* (?:quedado|sido)|se ha\w*|se da por|ya)\s+(?:ya\s+)?"
        r"(?:terminad|finalizad|completad|cerrad|acabad|entregad|conclui|hech)\w*",
    ),
    (
        TaskStatus.BLOCKED,
        r"\b(?:esta\w*|sigue\w*|queda\w*|continua\w*)\s+(?:bloquead|parad|detenid|paralizad)\w*",
    ),
    (TaskStatus.CANCELLED, r"\bse (?:cancela\w*|descarta\w*|ha\w* cancelado)\b"),
    (
        TaskStatus.IN_PROGRESS,
        r"\b(?:ha\w* (?:empezado|comenzado|arrancado)|ya (?:ha\w* )?(?:empez|comenz)\w+|"
        r"esta\w* en (?:curso|marcha))\b",
    ),
)
_FINISHED_BEFORE = re.compile(
    r"\b(?:hemos|ha\w*|se ha\w*)\s+(?:terminado|finalizado|completado|cerrado|entregado|acabado)\s+"
    r"(?:(?:de|con)\s+(?:\w+\s+)?)?(?:la|el|los|las)?\s*$"
)
_BECAUSE = re.compile(
    r"\b(?:(?:porque|ya que|debido a(?: que)?|por culpa de|por)\s+|"
    r"(?=(?:a la espera de|pendientes? de|hasta que)\b))"
)
_MOVED = re.compile(
    r"\b(?:se (?:retras|aplaz|pospon|adelant|muev|traslad)\w+|(?:se )?pasa\w* (?=al? )|"
    r"nueva fecha|(?:estara|quedara)\w* (?:list|terminad|acabad|disponibl)\w+|"
    r"(?:acabara|terminara|finalizara|se entregara)\w*)\s*:?"
)
_PERCENT = re.compile(
    r"(?:^\W*|"
    r"\b(?:al|en(?: el| un)?|lleva\w*(?: un)?|va\w* (?:por el|al|en el)|avance(?: del?)?:?))"
    r"\s*(\d{1,3})(?:[.,]\d+)?\s*(?:%|por ciento)"
)

# ── Tablas ──────────────────────────────────────────────────────────────────
_COLUMNS = {
    "owner": r"responsables?|quien|encargad\w*|asignad\w*|persona",
    "due": r"fechas?(?: limite| tope| prevista| de entrega)?|plazo|(?:para )?cuando|vencimiento",
    "state": r"estado|situacion",
    "impact": r"impacto|gravedad|severidad",
    "probability": r"probabilidad",
    "plan": r"mitigacion|respuesta|medidas?|contingencia",
    "title": r"descripcion|temas?|asuntos?|detalle|concepto|que",
    "skip": r"n[ºo°.]*|#|id|codigo|prioridad|observaciones|comentarios|notas",
    PointKind.TASK: r"accion\w*|tareas?|compromisos?",
    PointKind.RISK: r"riesgos?",
    PointKind.DECISION: r"decision\w*|acuerdos?",
    PointKind.ISSUE: r"incidencias?|problemas?",
    PointKind.CHANGE: r"cambios?|peticion\w*",
}
_FALLBACK = {
    Topic.ACTIONS: PointKind.TASK,
    Topic.DECISIONS: PointKind.DECISION,
    Topic.RISKS: PointKind.RISK,
    Topic.ISSUES: PointKind.ISSUE,
    Topic.CHANGES: PointKind.CHANGE,
}
_LEVELS = ((Level.HIGH, "alt|critic|muy alt|grave"), (Level.MEDIUM, "medi"), (Level.LOW, "baj"))


def _column(cell: str) -> str | None:
    plain = flat(cell).strip(" *_")
    return next((role for role, words in _COLUMNS.items() if re.fullmatch(words, plain)), None)


def _level(cell: str) -> Level | None:
    plain = flat(cell).strip()
    return next((level for level, start in _LEVELS if re.match(f"(?:{start})", plain)), None)


def _first_word(sentence: Sentence) -> str:
    first = re.match(r"\W*(\w+)", sentence.raw)
    return first[1] if first else ""


def _starts_with_action(sentence: Sentence) -> bool:
    """Empieza por un infinitivo conocido: «Enviar…», «Revisarlo…»."""
    word = normalize(_first_word(sentence))
    return re.sub(r"(?<=[aei]r)(?:l[aeo]s?|se)$", "", word) in infinitives()


def _as_infinitive(text: str) -> str:
    """«Enviará el contrato y preparará la demo» → «enviar el contrato y preparar la demo»."""

    def swap(match: re.Match[str]) -> str:
        return match[1] + (infinitive(match[2]) or match[2])

    text = re.sub(r"^(\W*)(\w+)", swap, text)
    return re.sub(r"(\s(?:y|e)\s+)(\w+)", lambda m: swap(m) if is_future(m[2]) else m[0], text)


class Reader:
    """Lee un acta frase a frase, con lo que ya se sabe del proyecto."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.people = _People(board.people)
        self.client = normalize(board.client) if board.client else None
        self.tasks = [t for t in board.data.tasks if t.status is not TaskStatus.CANCELLED]

    def points(self, passages: Sequence[Passage]) -> list[Point]:
        found: list[Point] = []
        header: list[str] = []
        for sentence in sentences(passages):
            if "|" not in sentence.raw:
                header = []
                found += self._read(sentence)
                continue
            cells = [c.strip() for c in sentence.raw.strip().strip("|").split("|")]
            roles = [_column(c) for c in cells if c]
            if roles and all(roles):
                header = [_column(c) or "skip" for c in cells]
            elif point := self._row(sentence, cells, header):
                found.append(point)
        return found

    def _read(self, sentence: Sentence) -> Iterator[Point]:
        if _NOISE.match(sentence.plain) or sentence.topic is Topic.IGNORED:
            return
        sentence = self._heard(sentence)
        if "?" in sentence.raw:
            if point := self._request(sentence):
                yield point
            return
        for clause in self._clauses(sentence):
            point = (
                self._progress(clause)
                or self._risk(clause)
                or self._open_decision(clause)
                or self._decision(clause)
                or self._issue(clause)
                or self._scope_change(clause)
                or self._task(clause)
            )
            if point is None and clause.topic is Topic.AGREEMENTS and clause.is_item:
                point = self._point(PointKind.DECISION, clause)
            if point is not None:
                yield point

    # ── Piezas comunes ──────────────────────────────────────────────────
    def _point(
        self,
        kind: PointKind,
        body: Sentence,
        *,
        owner: str = "",
        title: str | None = None,
        as_action: bool = False,
    ) -> Point | None:
        """`body` es la parte de la frase que da nombre al elemento."""
        # En lo demás la fecha no es un plazo: «lanzar el 20 de enero», «falta gente en agosto».
        has_due = kind in (PointKind.TASK, PointKind.OPEN_DECISION, PointKind.CHANGE)
        when = _when(body, self.board.held_on) if has_due else None
        if title is None:
            title = _without(body, when)
            title = _as_infinitive(title) if as_action else title
        title = headline(title)
        if len(title) < 4:
            return None
        return Point(
            kind=kind,
            quote=body.quote,
            locator=body.locator,
            title=title,
            owner=owner,
            due=body.raw[when[0] : when[1]].strip(" (,–—-") if when else "",
            from_customer=self._names_customer(body.quote),
            is_suspicious=body.is_suspicious,
        )

    def _names_customer(self, text: str) -> bool:
        plain = flat(text)
        return bool(re.search(r"\bclientes?\b", plain) or (self.client and self.client in plain))

    def _heard(self, sentence: Sentence) -> Sentence:
        """Quita quién lo dice y se queda con lo que dice."""
        turn = _TURN.match(sentence.raw)
        if turn and (self.people.is_known(turn[1]) or 2 <= len(turn[1].split()) <= 3):
            sentence = replace(sentence.cut(turn.end()), speaker=turn[1])
        if remark := _REMARK.match(sentence.plain):
            sentence = sentence.cut(remark.end())
        reported = _REPORTED.match(sentence.plain)
        if reported and not _NOT.search(reported[0]):
            return sentence.cut(reported.end())
        return sentence

    def _clauses(self, sentence: Sentence) -> Iterator[Sentence]:
        """«Marta enviará el contrato y Leo preparará la demo» son dos encargos."""
        start = 0
        for person in self.people.find(sentence)[1:]:
            joint = re.search(r"(?:[,;]|,?\s+y|,?\s+mientras)\s+$", sentence.plain[: person.start])
            after = re.match(r"\s+(?:se\s+)?(\w+)", sentence.raw[person.end :])
            if joint is None or after is None or infinitive(after[1]) is None:
                continue
            # «Marta y Leo revisarán» es un solo encargo: antes de la «y» no hay verbo.
            before = sentence.raw[start : joint.start()]
            if any(infinitive(w) for w in re.findall(r"\w+", before)):
                clause = sentence.cut(start, joint.start())
                yield replace(clause, quote=" ".join(clause.raw.split()))
                start = person.start
        if start:
            clause = sentence.cut(start)
            sentence = replace(clause, quote=" ".join(clause.raw.split()))
        yield sentence

    def _leading(self, sentence: Sentence) -> tuple[str, int] | None:
        """Quién encabeza la frase y dónde acaba su mención: «Marta y Leo …»."""
        found = self.people.find(sentence)
        if not found or sentence.plain[: found[0].start].strip(' "«([*_'):
            return None
        end = found[0].end
        for other in found[1:]:
            if not _AND.fullmatch(sentence.plain[end : other.start]):
                break
            end = other.end
        return sentence.raw[found[0].start : end].lstrip("@"), end

    # ── Avances de lo que ya está en el plan ────────────────────────────
    def _named_task(self, sentence: Sentence) -> tuple[TaskRow, int, int] | None:
        """La tarea de la que se habla y dónde se la nombra."""
        for task in sorted(self.tasks, key=lambda t: -len(t.task)):
            title = normalize(task.task)
            found = re.search(rf"(?<!\w){re.escape(title)}(?!\w)", sentence.plain) or re.search(
                rf"(?<![\w-]){re.escape(task.task_id)}(?![\w-])", sentence.raw
            )
            if found is None:
                continue
            # «Pruebas de carga» no es la tarea «Pruebas».
            if " " not in title and re.match(r"\s+del?\b", sentence.plain[found.end() :]):
                continue
            return task, found.start(), found.end()
        words = set(terms(sentence.raw))
        scored = []
        for task in self.tasks:
            known = set(terms(task.task))
            shared = len(known & words)
            if shared >= 2 and shared / len(known) >= 0.6:
                scored.append((shared / len(known), shared, task))
        scored.sort(key=lambda s: (-s[0], -s[1]))
        if not scored or (len(scored) > 1 and scored[0][:2] == scored[1][:2]):
            return None
        return scored[0][2], 0, 0

    def _progress(self, sentence: Sentence) -> Point | None:
        named = self._named_task(sentence)
        if named is None:
            return None
        task, start, end = named
        # «Si el arranque se retrasa…» no dice que se haya retrasado.
        if _NOT.search(sentence.plain[:start]):
            return None
        rest = sentence.cut(end)
        status, reason = None, ""
        if start and _FINISHED_BEFORE.search(sentence.plain[:start]):
            status = TaskStatus.DONE

        def is_about_it(said: re.Match[str]) -> bool:
            between = rest.plain[: said.start()]
            return not (_NOT.search(between) or _ASIDE.search(between))

        for candidate, pattern in _STATES:
            state = re.search(pattern, rest.plain) if status is None else None
            if state is None or not is_about_it(state):
                continue
            status = candidate
            why = _BECAUSE.search(rest.plain[state.end() :])
            if status is TaskStatus.BLOCKED and why:
                reason = headline(rest.raw[state.end() + why.end() :])
        due = ""
        moved = _MOVED.search(rest.plain)
        if moved and status is None and is_about_it(moved):
            after = rest.cut(moved.end())
            when = _when(after, self.board.held_on)
            if when and (when[0] <= 40 if "pasa" not in moved[0] else when[0] == 0):
                due = after.raw[when[0] : when[1]]
            elif when is None and "pasa" not in moved[0] and spanish.workdays(after.plain):
                due = rest.raw[moved.start() :]
        percent = _PERCENT.search(rest.plain)
        progress = float(percent[1]) if percent and is_about_it(percent) else None
        if progress is not None and progress >= 100 and status is None:
            status, progress = TaskStatus.DONE, None
        if status is None and progress is None and not due:
            return None
        return Point(
            kind=PointKind.PROGRESS,
            quote=sentence.quote,
            locator=sentence.locator,
            title=task.task,
            task=task.task_id,
            due=due,
            status=status,
            progress=progress,
            reason=reason,
            is_suspicious=sentence.is_suspicious,
        )

    # ── Riesgos, decisiones, incidencias y cambios ──────────────────────
    def _risk(self, sentence: Sentence) -> Point | None:
        if label := re.match(r"\W*riesgos?(?:\s*\d+)?\s*[:–—-]\s*", sentence.plain):
            return self._point(PointKind.RISK, sentence.cut(label.end()))
        said = re.search(
            r"\b(?:existe|hay|supone|vemos|se (?:identifica|detecta)|detectamos|corremos)\b"
            r"[^.]{0,30}?\b(riesgos? (?:\w+ )?de\b)",
            sentence.plain,
        )
        if said and not re.search(r"\b(?:no|sin|ningun\w*)\b", sentence.plain[: said.end()]):
            return self._point(PointKind.RISK, sentence.cut(said.start(1)))
        worry = re.search(r"\bpreocupa\w*\s+", sentence.plain)
        if worry and not re.search(r"\bno\b", sentence.plain[: worry.start()]):
            return self._point(PointKind.RISK, sentence.cut(worry.end()))
        if sentence.topic is Topic.RISKS and sentence.is_item:
            return self._point(PointKind.RISK, sentence)
        return None

    def _open_decision(self, sentence: Sentence) -> Point | None:
        said = re.search(
            r"\b(?:pendientes?|faltan?|quedan?|hay que|tiene\w* que|tendra\w* que|deb\w+|por|sin|"
            r"toca)\s+(?:por\s+|de\s+|pendiente\s+(?:de\s+)?)?"
            r"((?:decidir|elegir|escoger|acordar|aprobar)(l[oa]s?)?\b)",
            sentence.plain,
        )
        if said and said[2]:
            # «Tiene que decidirlo»: de qué se trata lo dice el apartado.
            title = f"Decidir: {sentence.section}" if sentence.section else None
            return self._point(PointKind.OPEN_DECISION, sentence, title=title) if title else None
        if said:
            return self._point(PointKind.OPEN_DECISION, sentence.cut(said.start(1)))
        waits = re.search(
            r"\b(?:pendientes?|a la espera) de (?:la |una |su )?"
            r"(?:decision|aprobacion|confirmacion|respuesta|visto bueno)\b",
            sentence.plain,
        )
        return self._point(PointKind.OPEN_DECISION, sentence) if waits else None

    def _decision(self, sentence: Sentence) -> Point | None:
        said = re.match(
            r"\W*(?:decision|acuerdo)(?:\s*n?[ºo.]?\s*\d+)?\s*[:–—-]\s*", sentence.plain
        ) or re.search(
            r"\b(?:se (?:ha |han )?(?:decid\w+|acord\w+|acuerd\w+)|"
            r"(?:hemos|han) (?:decidido|acordado)|decidimos|acordamos|quedamos en)\s+"
            r"(?:por unanimidad\s+)?(?:que\s+)?",
            sentence.plain,
        )
        if said and _NOT.search(sentence.plain[: said.start()]):
            return None
        if said:
            body = sentence.cut(said.end())
            # «Se acuerda que Marta envíe el informe» es un encargo, no una decisión.
            if task := self._task(replace(body, topic=Topic.OTHER, is_item=False)):
                return task
            when = _when(body, self.board.held_on)
            if when and _starts_with_action(body) and _DEADLINE.match(body.plain[when[0] :]):
                return self._point(PointKind.TASK, body)
            return self._point(PointKind.DECISION, body)
        settled = re.search(
            r"\b(?:se (?:ha |han )?(?:aprueba\w*|aprobo|aprobado|aprobaron|acepta\w*|acepto|"
            r"aceptado|descarta\w*|descarto|descartado|rechaza\w*|rechazo|rechazado)|"
            r"qued\w+ (?:aprobad|descartad|aceptad|rechazad)[oa]s?)\b",
            sentence.plain,
        )
        if settled and not re.search(r"\b(?:no|si)\b", sentence.plain[: settled.end()]):
            return self._point(PointKind.DECISION, sentence)
        if sentence.topic is Topic.DECISIONS and sentence.is_item:
            return self._point(PointKind.DECISION, sentence)
        return None

    def _issue(self, sentence: Sentence) -> Point | None:
        label = re.match(
            r"\W*(?:incidencia|problema|error|fallo|bloqueo|impedimento)s?(?:\s*\d+)?"
            r"\s*[:–—-]\s*",
            sentence.plain,
        )
        if label:
            return self._point(PointKind.ISSUE, sentence.cut(label.end()))
        said = re.search(
            r"\b(?:no funciona\w*|ha\w* fallado|esta\w* fallando|se ha\w* caido|"
            r"hay (?:un |una |varios |muchos )?(?:problemas?|errores?|fallos?) (?:con|en|de)|"
            r"no lo ha\w* hecho|sigue\w* sin (?:llegar|funcionar|responder|contestar))\b",
            sentence.plain,
        )
        if said or (sentence.topic is Topic.ISSUES and sentence.is_item):
            return self._point(PointKind.ISSUE, sentence)
        return None

    def _scope_change(self, sentence: Sentence) -> Point | None:
        label = re.match(
            r"\W*(?:cambio|peticion|solicitud)s?(?: de alcance| del cliente)?(?:\s*\d+)?"
            r"\s*[:–—-]\s*",
            sentence.plain,
        )
        if label:
            return self._point(PointKind.CHANGE, sentence.cut(label.end()))
        said = re.search(
            r"\b(?:piden?|solicitan?|ha\w* (?:pedido|solicitado)|quieren?|pidio|pidieron)\s+"
            r"(?:tambien\s+)?(?:que se\s+)?(?=(?:anad|inclu|ampli|incorpor|agreg|modific|cambi|"
            r"sustitu|quit|elimin|un |una |otr[oa]s? |mas |nuev))",
            sentence.plain,
        )
        if said and not self._leading(sentence):
            return self._point(PointKind.CHANGE, sentence.cut(said.end()), as_action=True)
        if sentence.topic is Topic.CHANGES and sentence.is_item:
            return self._point(PointKind.CHANGE, sentence)
        return None

    # ── Tareas ──────────────────────────────────────────────────────────
    def _request(self, sentence: Sentence) -> Point | None:
        """«Ana, ¿puedes revisar los datos?» Cualquier otra pregunta no compromete a nadie."""
        leading = self._leading(sentence)
        asks = _REQUEST.match(sentence.plain[leading[1] :]) if leading else None
        if leading is None or asks is None:
            return None
        rest = sentence.cut(leading[1] + asks.end())
        rest = rest.cut(0, rest.raw.index("?") if "?" in rest.raw else None)
        return self._point(PointKind.TASK, rest, owner=leading[0], as_action=True)

    def _task(self, sentence: Sentence) -> Point | None:
        is_action = sentence.topic is Topic.ACTIONS and sentence.is_item
        if label := _LABEL.match(sentence.plain):
            sentence, is_action = sentence.cut(label.end()), True
        for person in self.people.find(sentence):
            # «Carmen pide a Leo que revise el contrato.»
            if _ASKED.search(sentence.plain[: person.start]):
                sentence = sentence.cut(person.start)
                break
        if sentence.speaker and (point := self._spoken(sentence, is_action)):
            return point
        if leading := self._leading(sentence):
            return self._committed(sentence, *leading)
        owner, rest = self._assigned(sentence)
        if owner:
            return self._point(PointKind.TASK, rest, owner=owner, as_action=True)
        if needed := _NEEDED.match(sentence.plain):
            return self._point(PointKind.TASK, sentence.cut(needed.end()))
        if point := self._outsider(sentence):
            return point
        if is_action or (sentence.is_item and _starts_with_action(sentence)):
            return self._point(PointKind.TASK, sentence, as_action=True)
        return None

    def _committed(self, sentence: Sentence, who: str, end: int) -> Point | None:
        """«Marta enviará…», «Leo se encarga de…», «Ana – revisar…»."""
        rest = sentence.cut(end)
        if takes := _TAKES.match(sentence.plain[end:]):
            rest = sentence.cut(end + takes.end())
            if _starts_with_action(rest):
                return self._point(PointKind.TASK, rest, owner=who)
            # «Se encarga de la formación»: sobra el artículo.
            noun = re.match(r"(?:del?\s+)?(?:la|el|los|las)?\s*", rest.plain)
            rest = rest.cut(noun.end() if noun else 0)
            return self._point(PointKind.TASK, rest, owner=who)
        rest = rest.cut(re.match(r"(?:que |se )*", rest.plain).end())  # type: ignore[union-attr]
        is_marked = re.match(r"\s*[:–—-]", sentence.plain[end:]) is not None
        if is_marked or infinitive(_first_word(rest)) or _starts_with_action(rest):
            return self._point(PointKind.TASK, rest, owner=who, as_action=True)
        return None

    def _spoken(self, sentence: Sentence, is_action: bool) -> Point | None:
        """«Marta: revisar el contrato» o «Marta: yo me encargo de hablar con el banco»."""
        filler = _FILLER.match(sentence.plain)
        rest = sentence.cut(filler.end() if filler else 0)
        takes = re.match(
            r"(?:me (?:encargo|ocupo)(?: yo)? de(?=l?\b)|me comprometo a|voy a|tengo que)\s+",
            rest.plain,
        )
        if takes:
            return self._point(
                PointKind.TASK, rest.cut(takes.end()), owner=sentence.speaker, as_action=True
            )
        word = _first_word(rest)
        promises = word.endswith("é") and infinitive(word) is not None
        listed = sentence.is_item or sentence.topic in (Topic.ACTIONS, Topic.AGREEMENTS)
        if (
            is_action
            or promises
            or _starts_with_action(rest)
            or (listed and infinitive(word) is not None)
        ):
            return self._point(PointKind.TASK, rest, owner=sentence.speaker, as_action=True)
        return None

    def _assigned(self, sentence: Sentence) -> tuple[str, Sentence]:
        """Responsable y lo demás: «Enviar el contrato (Marta, 15/01)», «… Responsable: Marta»."""
        for person in self.people.find(sentence):
            before, after = sentence.plain[: person.start], sentence.plain[person.end :]
            said = _RESPONSIBLE.search(before)
            tail = re.search(r"(?:\(|\s[–—-]\s|\[|\s)$", before)
            alone = re.match(r"\s*(?:[,;/–—-][^.]{0,30})?[)\].]*\s*$", after)
            is_marked = sentence.raw[person.start] == "@"
            if said is None and not (
                sentence.is_item and alone and tail and (tail[0].strip() or is_marked)
            ):
                continue
            start = (said or tail).start()  # type: ignore[union-attr]
            raw, plain = (
                f"{text[:start]} {text[person.end :].lstrip(' .;')}"
                for text in (sentence.raw, sentence.plain)
            )
            return person.text, replace(sentence, raw=raw, plain=plain).cut(0)
        return "", sentence

    def _outsider(self, sentence: Sentence) -> Point | None:
        """«El cliente enviará…», «El equipo prepara…»: se compromete quien no es una persona."""
        if team := _TEAM.match(sentence.plain):
            rest = sentence.cut(team.end())
            word = _first_word(rest)
            if infinitive(word) and (sentence.is_item or is_future(word)):
                return self._point(PointKind.TASK, rest, as_action=True)
            return None
        actor = _ACTOR.match(sentence.plain)
        # Una empresa o alguien de fuera, por su nombre.
        is_named = actor is None
        if actor is None:
            actor = re.match(rf"\W*{_NAME}", sentence.raw)
            named = terms(actor[0]) if actor else []
            if not named or named[0] in _NOT_NAMES:
                return None
        assert actor is not None
        found = list(re.finditer(r"\w+", sentence.raw))
        for i, match in enumerate(found[1:11], start=1):
            plain = normalize(match[0])
            if plain in ("no", "que", "si", "y") or sentence.raw[match.start() - 1] == ",":
                return None
            following = " ".join(normalize(w[0]) for w in found[i : i + 3])
            is_owed = re.match(r"(?:tiene\w*|tendra\w*) que \w+(?:ar|er|ir)\b", following)
            if is_owed or (match.start() >= actor.end() and is_future(match[0])):
                return self._point(PointKind.TASK, sentence)
        # «Laura prepara el presupuesto antes del 15»: en presente solo compromete con un plazo.
        verb = re.match(r"\s+(?:se\s+|nos\s+)?(\w+)", sentence.raw[actor.end() :])
        when = _when(sentence, self.board.held_on)
        if verb is None or when is None or infinitive(verb[1]) is None:
            return None
        if is_named and not _DEADLINE.match(sentence.plain[when[0] : when[1]]):
            return None
        return self._point(PointKind.TASK, sentence)

    # ── Tablas ──────────────────────────────────────────────────────────
    def _row(self, sentence: Sentence, cells: list[str], header: list[str]) -> Point | None:
        """Por su columna si la fila está completa; si no, por lo que parece cada celda."""
        named: dict[str, str] = {}
        if len(cells) == len(header):
            named = {role: cell for role, cell in zip(header, cells, strict=True) if cell}
        else:
            for cell in (c for c in cells if c):
                plain = flat(cell)
                is_date = spanish.dates(plain, self.board.held_on) or spanish.VAGUE.search(plain)
                if "due" not in named and is_date and len(cell) <= 30:
                    named["due"] = cell
                elif "owner" not in named and self.people.is_known(cell):
                    named["owner"] = cell
                elif len(cell) > len(named.get("title", "")):
                    named["title"] = cell
        if re.match(r"(?:hech|cerrad|completad|finalizad|terminad)", flat(named.get("state", ""))):
            return None
        kinds = [role for role in header if isinstance(role, PointKind)]
        kind = kinds[0] if kinds else _FALLBACK.get(sentence.topic)
        if kind is None and (named.get("owner") or named.get("due")):
            kind = PointKind.TASK
        title = headline(named.get(kind or "", "") or named.get("title", ""))
        if kind is None or len(title) < 4 or re.fullmatch(r"[\W\d]*", title):
            return None
        return Point(
            kind=kind,
            quote=sentence.quote,
            locator=sentence.locator,
            title=title,
            owner=named.get("owner", ""),
            due=named.get("due", ""),
            reason=named.get("plan", "") if kind is PointKind.RISK else "",
            probability=_level(named.get("probability", "")),
            impact=_level(named.get("impact", "")),
            from_customer=self._names_customer(sentence.quote),
            is_suspicious=sentence.is_suspicious,
        )


def read_minutes(passages: Sequence[Passage], board: Board) -> list[Point]:
    return Reader(board).points(passages)


def meeting_day(passages: Sequence[Passage], today: dt.date) -> dt.date | None:
    """Cuándo fue la reunión, si el principio del acta lo dice."""
    texts = [t for s in list(sentences(passages))[:15] for t in (flat(s.section), s.plain)]
    for text in dict.fromkeys(texts):
        if re.search(r"\b(?:proxima|siguiente|antes)\b", text) or not re.search(
            r"\b(?:reunion|reunidos|acta|fecha|sesion|celebrad\w+|comite|visita)\b", text
        ):
            continue
        for day in spanish.dates(text, today):
            # Una reunión de la que hay acta ya ha pasado.
            if day > today:
                day = day.replace(year=day.year - 1)
            if day <= today:
                return day
    return None
