"""Motor incluido: responde sin proveedor de IA y sin que nada salga del servidor.

No conversa ni redacta. Reconoce de qué se pregunta, ejecuta las mismas herramientas
que usaría un modelo y muestra sus conclusiones, que ya vienen redactadas. Cuando no
entiende la pregunta lo dice y ofrece las que sí sabe responder.
"""

from __future__ import annotations

import calendar
import datetime as dt
import itertools
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from app.assistant import spanish
from app.assistant.routine_words import is_unsupported, read_routine
from app.assistant.toolbox import ALL, Scoped, Toolbox
from app.assistant.tools.figures import find_kpi
from app.charts.suggest import suggest_chart
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.rag.search import normalize, terms
from app.models import Project
from app.schemas.domain import TaskRow, TaskStatus
from app.services.kpis import workspace_kpis


@dataclass(frozen=True, slots=True)
class Step:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    # Conclusiones que se muestran: de `skip` a `stop`. Sin valor, hasta la última.
    stop: int | None = None
    skip: int = 0


@dataclass(frozen=True, slots=True)
class Plan:
    """Qué consultar para responder y qué se puede preguntar después."""

    steps: tuple[Step, ...] = ()
    follow_ups: tuple[str, ...] = ()
    # Respuesta directa cuando no hay nada que consultar.
    say: str | None = None
    # No se ha reconocido la pregunta: se prueba suerte en los documentos.
    is_guess: bool = False
    # Partes de lo pedido que no se han entendido, tal como se escribieron.
    skipped: tuple[str, ...] = ()


CAPABILITIES = (
    "Puedo decirte cómo va un proyecto o toda la cartera, qué está bloqueado o vencido, cuándo "
    "acabará y con qué probabilidad, cómo van el presupuesto y la carga del equipo, buscar en "
    "los documentos, simular cambios, dibujar gráficos y preparar tareas, riesgos o informes para "
    "que los confirmes."
)
STARTERS = (
    "¿Cómo van los proyectos?",
    "¿Qué es lo más urgente?",
    "¿Qué tareas están bloqueadas?",
)


def has(pattern: str, text: str) -> bool:
    return re.search(rf"\b(?:{pattern})\b", text) is not None


@dataclass(slots=True)
class Reading:
    """La pregunta, con lo que se reconoce en ella."""

    raw: str
    text: str
    today: dt.date
    scoped: Sequence[Scoped]
    kpis: dict[str, Kpi]
    # Referencia para las herramientas: código, «*» o None (el que está abierto).
    project: str | None
    # Proyecto único del que se habla, si lo hay.
    item: Scoped | None
    # El proyecto se nombra en la pregunta, no es solo el que está abierto.
    is_named: bool
    people: list[str]
    task: TaskRow | None
    can_write: bool = True

    @property
    def scope(self) -> dict[str, Any]:
        return {"project": self.project} if self.project else {}

    @property
    def name(self) -> str:
        return self.item.name if self.item else "el proyecto"

    def has(self, pattern: str) -> bool:
        return has(pattern, self.text)


# ── Qué se nombra ───────────────────────────────────────────────────────────
_GENERIC = frozenset(terms("proyecto de la app gestión nuevo nueva cliente clientes sede"))


def mentioned_project(text: str, projects: Sequence[Project]) -> Project | None:
    """Por código, por nombre completo o por una palabra que solo tenga uno."""
    for project in projects:
        if has(re.escape(normalize(project.code)), text):
            return project
        if normalize(project.name) in text:
            return project
    words = set(terms(text))
    scores = {p.id: len(words & (set(terms(p.name)) - _GENERIC)) for p in projects}
    best = max(scores.values(), default=0)
    matches = [p for p in projects if scores[p.id] == best]
    return matches[0] if best and len(matches) == 1 else None


def _mentioned_people(text: str, scoped: Sequence[Scoped]) -> list[str]:
    names: dict[str, None] = {}
    for item in scoped:
        names |= dict.fromkeys(r.resource for r in item.analysis.data.resources)
        names |= dict.fromkeys(t.owner for t in item.analysis.data.tasks if t.owner)
    found = [n for n in names if has(re.escape(normalize(n)), text)]
    if found:
        return found
    first = [n for n in names if has(re.escape(normalize(n).split()[0]), text)]
    # Dos personas con el mismo nombre de pila: no se elige por ninguna.
    return first if len({normalize(n).split()[0] for n in first}) == len(first) else []


# Claves de tarea que en minúscula son palabras: «asígnala a Marta» no habla de la tarea A.
_WORDS = frozenset("aeouy")


def _mentioned_task(raw: str, item: Scoped | None) -> TaskRow | None:
    if item is None:
        return None
    text = normalize(raw)
    tasks = item.analysis.data.tasks
    for task in tasks:
        key = normalize(task.task_id)
        named = re.search(rf"\b{task.task_id}\b", raw) if key in _WORDS else None
        if named or (key not in _WORDS and has(re.escape(key), text)):
            return task
        if normalize(task.task) in text:
            return task
    words = set(terms(text))
    scored = []
    for task in tasks:
        title = set(terms(task.task))
        shared = len(title & words)
        # Con la mitad de las palabras del título basta para reconocerla.
        if shared and shared >= len(title) / 2 and task.is_open:
            scored.append((shared / len(title), shared, task))
    scored.sort(key=lambda s: (-s[1], -s[0]))
    if not scored or (len(scored) > 1 and scored[0][:2] == scored[1][:2]):
        return None
    return scored[0][2]


async def read(box: Toolbox, question: str) -> Reading:
    text = re.sub(r"[¿?¡!«»\"“”]", " ", normalize(question))
    text = re.sub(r"\s+", " ", text).strip()
    project = named = mentioned_project(text, box.projects)
    wants_all = has(r"todos los proyectos|cartera|portfolio|mis proyectos|los proyectos", text)
    if project is None and not wants_all:
        project = box.focus or (box.projects[0] if len(box.projects) == 1 else None)
    scoped = await box.load((project,) if project else box.projects)
    item = scoped[0] if project else None
    async with box.context.db.sessions() as db:
        kpis = await workspace_kpis(db, box.principal.tenant.id)
    return Reading(
        raw=question.strip(),
        text=text,
        today=box.today,
        scoped=scoped,
        kpis=kpis,
        project=project.code if project else ALL,
        item=item,
        is_named=named is not None,
        people=_mentioned_people(text, scoped),
        task=_mentioned_task(question, item),
        can_write=box.principal.can_write,
    )


# ── Propuestas ──────────────────────────────────────────────────────────────
_CREATE = re.compile(
    r"^\W*(?:por favor,?\s*)?(?:puedes\s+|podrías\s+|quiero\s+)?"
    r"(?:cr[eé]a(?:r|me)?|a[ñn]ad(?:e|ir|eme)|agrega(?:r)?|apunta(?:r)?|registra(?:r)?|"
    r"abr(?:e|ir)|pon(?:er)?|anota(?:r)?|da(?:r)? de alta)\s+"
    r"(?:una?\s+|el\s+|la\s+)?(?:nuev[oa]\s+)?"
    r"(tarea|hito|riesgo|incidencia|decisi[oó]n|cambio)\s*(.*)$",
    re.IGNORECASE | re.DOTALL,
)
_WHEN = r"(?=\d|día|dia|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|pr[oó]ximo|mes)"
_TITLE_END = re.compile(
    r"\s*(?:[,;.]\s|[,;.]$|\s(?:asignad[oa]|a cargo de|responsable|con fecha|con prioridad|"
    r"de prioridad|prioridad|para mañana|en el proyecto|con probabilidad|con impacto)\b|"
    rf"\s(?:antes del|para el|hasta el|el|este) {_WHEN})",
    re.IGNORECASE,
)
_LEVELS = {"HIGH": r"alt[oa]s?|urgente|critic[oa]", "LOW": r"baj[oa]s?", "MEDIUM": r"medi[oa]s?"}


def _level(text: str) -> str | None:
    return next((level for level, pattern in _LEVELS.items() if has(pattern, text)), None)


def _title(rest: str, people: Sequence[str]) -> str:
    """Lo que nombra el elemento, sin quién lo lleva ni para cuándo."""
    quoted = re.search(r"[«\"“]([^»\"”]+)[»\"”]", rest)
    if quoted:
        return quoted[1].strip()
    text = re.sub(
        r"^\s*(?::|para que|para|de que|de|que|llamad[oa]|sobre)\s*", "", rest, flags=re.IGNORECASE
    )
    for person in people:
        for name in (person, person.split()[0]):
            pattern = rf"\s*,?\s*(?:para|a|de)\s+{re.escape(name)}\b"
            text = re.sub(pattern, ",", text, flags=re.IGNORECASE)
    text = _TITLE_END.split(text, maxsplit=1)[0].strip(" ,.;:")
    return f"{text[:1].upper()}{text[1:]}"[:240]


def _creation(r: Reading) -> dict[str, Any] | None:
    match = _CREATE.match(r.raw)
    if match is None:
        return None
    what, rest = normalize(match[1]), match[2]
    title = _title(rest, r.people)
    if not title:
        return None
    days = spanish.dates(normalize(rest), r.today)
    owner = {"owner": r.people[0]} if r.people else {}
    level = _level(normalize(rest))
    body: dict[str, Any]
    if what in ("tarea", "hito"):
        body = {"title": title, **owner}
        if days:
            body["planned_end"] = str(days[-1])
            if len(days) > 1:
                body["planned_start"] = str(days[0])
        if level:
            body["priority"] = level
        if what == "hito":
            body["milestone"] = True
        return {"kind": "create_task", "body": body}
    due = {"due_date": str(days[-1])} if days else {}
    if what == "riesgo":
        probability = re.search(r"probabilidad (\w+)", normalize(rest))
        impact = re.search(r"impacto (\w+)", normalize(rest))
        body = {"description": title, **owner, **due}
        # «Impacto alto» no dice nada de la probabilidad.
        other = "MEDIUM" if probability or impact else level or "MEDIUM"
        body["probability"] = (_level(probability[1]) if probability else None) or other
        body["impact"] = (_level(impact[1]) if impact else None) or other
        return {"kind": "create_risk", "body": body}
    kinds = {"incidencia": "ISSUE", "decision": "DECISION", "cambio": "CHANGE"}
    body = {"kind": kinds[what], "title": title, **owner, **due}
    if what == "incidencia":
        body["severity"] = level or "MEDIUM"
    return {"kind": "create_register", "body": body}


_STATES = (
    (TaskStatus.DONE, r"terminad[oa]|hech[oa]|completad[oa]|cerrad[oa]|finalizad[oa]"),
    (TaskStatus.BLOCKED, r"bloquead[oa]"),
    (TaskStatus.IN_PROGRESS, r"en curso|empezad[oa]|iniciad[oa]|en marcha"),
    (TaskStatus.CANCELLED, r"cancelad[oa]|descartad[oa]"),
    (TaskStatus.NOT_STARTED, r"pendiente|sin empezar"),
)


def _update(r: Reading) -> dict[str, Any] | None:
    if r.task is None:
        return None
    body: dict[str, Any] = {}
    if r.has(r"marca\w*|pon\w*|pasa\w*|da|cambia\w*|actualiza\w*"):
        state = next((s for s, pattern in _STATES if r.has(pattern)), None)
        if state is not None:
            body["status"] = state.value
    if r.has(r"asigna\w*|reasigna\w*") and r.people:
        body["owner"] = r.people[-1]
    if r.has(r"pon\w*|actualiza\w*|marca\w*") and (pct := spanish.percent(r.text)) is not None:
        body["progress_pct"] = min(100.0, pct)
        body.pop("status", None)
    if r.has("prioridad") and (level := _level(r.text)):
        body["priority"] = level
    days = spanish.dates(r.text, r.today)
    if r.has(r"mueve\w*|cambia\w*|pasa\w*|replanifica\w*") and days and not body:
        body["planned_end"] = str(days[-1])
    return {"kind": "update_task", "task": r.task.task_id, "body": body} if body else None


# «Marca B4 como terminada y crea la tarea…»: dónde empieza cada orden. Solo cuentan los
# imperativos: en «crea la tarea Revisar y cambiar el contrato» hay una sola.
_ORDER = (
    r"(?:cr[eé]a|a[ñn][aá]de|agr[eé]ga|ap[uú]nta|reg[ií]stra|abre|an[oó]ta|m[aá]rca|pon|p[aá]sa|"
    r"c[aá]mbia|actual[ií]za|as[ií]gna|reas[ií]gna|mu[eé]ve|replanif[ií]ca|haz|prepara|gen[eé]ra|"
    r"dib[uú]ja|m[aá]nda|env[ií]a|recu[eé]rda|av[ií]sa)(?:me|se)?(?:l[aeo]s?)?"
)
_NEXT_ORDER = re.compile(
    r"(?:\s*[,;.]\s*(?:y\s+)?|\s+y\s+)(?:luego\s+|despu[eé]s\s+|tambi[eé]n\s+|adem[aá]s,?\s+)*"
    rf"(?={_ORDER}\b)",
    re.IGNORECASE,
)


def _orders(r: Reading) -> list[Reading]:
    """Cada orden de la frase por separado, con la persona y la tarea que nombra."""
    # Lo que va entre comillas es un título: ahí dentro no empieza nada.
    hidden = re.sub(r"[«\"“][^»\"”]*[»\"”]", lambda m: "_" * len(m[0]), r.raw)
    cuts = [(0, 0), *(m.span() for m in _NEXT_ORDER.finditer(hidden)), (len(r.raw), 0)]
    parts = [r.raw[a[1] : b[0]] for a, b in itertools.pairwise(cuts)]
    if len(parts) == 1:
        return [r]
    pieces = []
    for raw in parts:
        text = normalize(raw)
        people = _mentioned_people(text, r.scoped)
        pieces.append(
            replace(r, raw=raw, text=text, people=people, task=_mentioned_task(raw, r.item))
        )
    return pieces


def _propose(r: Reading) -> Plan | None:
    items: list[dict[str, Any]] = []
    others: list[Step] = []
    skipped: list[str] = []
    before: TaskRow | None = None
    for piece in _orders(r):
        # «…y asígnala a Marta»: la de antes.
        is_same = piece.task is None and before is not None
        order = replace(piece, task=before) if is_same else piece
        change = _creation(piece) or _update(order)
        if change is None:
            if _follow_creation(piece, items):
                continue
            other = _report(piece) or (_chart(piece) if items else None)
            if other and other.steps:
                others += other.steps
            else:
                skipped.append(piece.raw.strip(" ,.;"))
            continue
        before = order.task if change["kind"] == "update_task" else None
        last = items[-1] if items else {}
        if change["kind"] == "update_task" and last.get("task") == change["task"]:
            last["body"] |= change["body"]
        else:
            items.append(change)
    if not items:
        return None
    if r.item is None:
        return _ask_project(r)
    propose = Step("propose_changes", {"project": r.project, "items": items})
    return Plan((propose, *others), skipped=tuple(skipped))


def _follow_creation(r: Reading, items: Sequence[dict[str, Any]]) -> bool:
    """«Crea la tarea X y asígnala a Marta»: completa lo que se acaba de crear."""
    if not items or not items[-1]["kind"].startswith("create_"):
        return False
    if not (r.has(r"(?:re)?asigna\w*") and r.people):
        return False
    items[-1]["body"]["owner"] = r.people[-1]
    return True


# De la plantilla más concreta a la más general.
_TEMPLATES = (
    ("finance", r"economic\w*|financier\w*|presupuest\w*|costes?|gastos?"),
    ("risks", r"riesgos?|calidad|incidencias?"),
    ("team", r"equipos?|cargas?|recursos"),
    ("steering", r"comite|seguimiento|direccion|mensual"),
)
_PERIODS = ((90, r"trimestr\w*"), (30, r"mensual|mes"), (14, r"quincena\w*"), (7, r"semana\w*"))


def _report(r: Reading) -> Plan | None:
    """«Prepara el informe semanal», «necesito una presentación para el comité»."""
    asks = r.has(
        r"crea\w*|genera\w*|prepara\w*|haz\w*|hacer?|redacta\w*|monta\w*|necesito|quiero|dame|"
        r"nuev[oa]"
    )
    if re.match(r"(?:informe|reporte)\b", r.text) is None and not (
        asks and r.has(r"informes?|reportes?|presentacion\w*|diapositivas|powerpoint")
    ):
        return None
    args: dict[str, Any] = {"template": _template(r), "projects": [r.project]}
    if days := next((n for n, pattern in _PERIODS if r.has(pattern)), None):
        args["days"] = days
    return Plan(
        (Step("propose_report", args),),
        ("¿Qué es lo más urgente?", "¿Qué ha cambiado esta semana?"),
    )


def _template(r: Reading) -> str:
    key = next((name for name, pattern in _TEMPLATES if r.has(pattern)), "weekly")
    return "portfolio" if r.item is None and key in ("weekly", "steering") else key


def _routine(r: Reading) -> Plan | None:
    """«Avísame cuando…», «cada lunes envíame el informe semanal»."""
    if is_unsupported(r.raw):
        return Plan(
            say="Las rutinas se repiten cada día laborable, cada semana o cada mes. "
            "Dímelo con uno de esos ritmos y te la preparo.",
            follow_ups=("Cada lunes envíame el informe semanal",),
        )

    def kpi_in(text: str) -> str | None:
        found = _kpi(replace(r, text=text))
        return found.key if found else None

    found = read_routine(r.raw, find_kpi=kpi_in, template=lambda _: _template(r))
    if found is None:
        return None
    trigger, action = found
    is_shared = action["kind"] == "task" or action.get("to") in ("team", "lead")
    needs_one = trigger["kind"] == "calendar" or action["kind"] != "notify"
    if r.item is None and is_shared and needs_one:
        return _ask_project(r)
    args = {"trigger": trigger, "action": action, "project": r.project}
    return Plan(
        (Step("propose_routine", args),),
        ("¿Qué tareas están bloqueadas?", "¿Qué alertas hay abiertas?"),
    )


def _ask_project(r: Reading) -> Plan:
    names = [i.name for i in r.scoped[:3]]
    return Plan(
        say="¿De qué proyecto? Dímelo en la pregunta o ábrelo antes de preguntar.",
        follow_ups=tuple(f"{r.raw.rstrip(' ?.')} en {n}" for n in names),
    )


# ── Simulaciones ────────────────────────────────────────────────────────────
def _simulate(r: Reading) -> Plan | None:
    trigger = r.has(r"que pasa(?:ria)?|y si|que ocurre|simula\w*|si") and r.has(
        r"si|simula\w*|escenario"
    )
    if not trigger:
        return None
    change = _change(r)
    if change is None:
        return None
    if r.item is None:
        return _ask_project(r)
    return Plan(
        (Step("simulate_changes", {"project": r.project, "changes": [change]}),),
        ("¿Qué tareas están en la ruta crítica?", "¿Quién está más cargado?"),
    )


def _replan(r: Reading) -> Plan | None:
    asks = r.has(
        r"reajust\w*|replanific\w*|reprogram\w*|reorganiz\w*|nivel\w* (?:la carga|el plan)|"
        r"recalcul\w* (?:el plan|las fechas)|(?:plan|fechas) (?:realistas?|que se puedan?)"
    )
    if not asks:
        return None
    if r.item is None:
        return _ask_project(r)
    early = r.has(r"adelant\w*|cuanto antes|lo antes posible")
    return Plan(
        (Step("propose_replan", {"project": r.project, "pull_forward": early}),),
        ("¿Quién está más cargado?", "¿Cuándo terminará el proyecto?"),
    )


def _baseline(r: Reading) -> Plan | None:
    if not r.has(
        r"linea base|lineas base|baseline|plan (?:inicial|original|de partida)|"
        r"(?:desde el|respecto al|frente al) (?:principio|inicio|plan)|"
        r"ha (?:crecido|cambiado) el (?:alcance|plan)|crecimiento del (?:alcance|plan)"
    ):
        return None
    if r.item is None:
        return _ask_project(r)
    return Plan(
        (Step("compare_with_baseline", {"project": r.project}),),
        ("¿Cuándo terminará el proyecto?", "Reajusta el plan" if r.can_write else "¿Cómo va?"),
    )


def _change(r: Reading) -> dict[str, Any] | None:
    window = spanish.period(r.text, r.today)
    finish = r.item.analysis.schedule.projected_finish if r.item else None
    if r.people and r.has(
        r"va|vaya|vacaciones|baja|falta\w*|ausent\w*|sin|deja\w*|sale|salga|marcha\w*|enferm\w*|"
        r"no (?:este|esta|puede|pueda)"
    ):
        start, end = window or (r.today, finish or r.today + dt.timedelta(days=30))
        away = r.has(r"vacaciones|ausent\w*|baja|enferm\w*|falta\w*")
        return {
            "kind": "remove_resource",
            "resource": r.people[0],
            "start": str(start),
            "end": str(end),
            "mode": "pause" if away else "redistribute",
        }
    if r.has(r"contrata\w*|incorpora\w*|refuerz\w*|otra persona|una persona mas|mas gente") or (
        r.has(r"anad\w*|sum\w*") and r.has(r"persona|alguien|recurso")
    ):
        start = window[0] if window else r.today + dt.timedelta(days=7)
        until = window[1] if window and window[1] != start else finish
        limit = max(until or start, start + dt.timedelta(days=28))
        roles = {
            p.role
            for i in r.scoped
            for p in i.analysis.data.resources
            if p.role and set(terms(p.role)) <= set(terms(r.text))
        }
        return {
            "kind": "add_capacity",
            "role": next(iter(roles), None),
            "start": str(start),
            "end": str(limit),
        }
    if r.task is not None:
        delay = spanish.workdays(r.text)
        if r.has(r"desbloque\w*|resuelv\w*|resolver\w*"):
            on = spanish.dates(r.text, r.today)
            when = on[0] if on else r.today + dt.timedelta(days=1)
            return {"kind": "resolve_block", "task": r.task.task_id, "on": str(when)}
        if r.has(r"quit\w*|elimin\w*|descart\w*|sin") and not delay:
            return {"kind": "drop_task", "task": r.task.task_id}
        if r.has(r"retras\w*|tarda\w*|alarg\w*|se va") or delay:
            return {"kind": "delay_task", "task": r.task.task_id, "workdays": delay or 5}
    pct = spanish.percent(r.text)
    if pct is not None and r.has(r"trabajo|esfuerzo|alcance|horas|mas|menos"):
        less = r.has(r"menos|reduc\w*|recort\w*|baj\w*")
        return {"kind": "scale_effort", "pct": max(-90.0, -pct if less else pct)}
    days = spanish.dates(r.text, r.today)
    if days and r.has(r"fecha|plazo|entreg\w*|compromis\w*|mov\w*|aplaz\w*|hasta"):
        return {"kind": "move_deadline", "end": str(days[-1])}
    return None


# ── Preguntas ───────────────────────────────────────────────────────────────
def _chart(r: Reading) -> Plan | None:
    if not r.has(
        r"graficos?|graficas?|diagramas?|dibuja\w*|visualiza\w*|barras|tarta|mapa de calor|matriz"
    ):
        return None
    spec = suggest_chart(r.raw, r.kpis, _people(r))
    if spec is None:
        return Plan(
            say="No he reconocido qué quieres representar. Dime qué datos y cómo repartirlos.",
            follow_ups=(
                "Gráfico de tareas por responsable",
                "Matriz de riesgos",
                "Evolución del avance por proyecto",
            ),
        )
    raw = spec.model_dump(mode="json", exclude_defaults=True)
    projects = [r.project] if r.project else []
    return Plan(
        (Step("create_chart", {"spec": raw, "projects": projects}),),
        ("¿Qué tareas están vencidas?", "¿Cómo ha evolucionado el avance?"),
    )


def _people(r: Reading) -> list[str]:
    return [p.resource for i in r.scoped for p in i.analysis.data.resources]


_PAPERS = (
    r"documentos?|actas?|contratos?|segun|dice\w*|pone|clausulas?|penalizacion\w*|garantias?|"
    r"presentacion\w*|acord\w*|acuerdos?|reunion\w*|comite"
)


def _documents(r: Reading) -> Plan | None:
    if not r.has(_PAPERS):
        return None
    follow_ups = ("¿Qué decisiones están pendientes?", "¿Qué ha cambiado esta semana?")
    words = _keywords(r)
    if _ONLY_PAPERS.fullmatch(normalize(words)):
        return Plan((Step("search_documents", r.scope),), follow_ups)
    return Plan((Step("search_documents", {**r.scope, "query": words}, stop=4),), follow_ups)


# «¿Qué documentos hay?»: se pide la lista, no buscar esa palabra.
_ONLY_PAPERS = re.compile(
    r"(?:(?:resum\w*|list\w*|dame|ver|mira\w*|ensena\w*|tenemos|tiene|existen|subidos?|"
    r"documentos?|actas?|contratos?)\s*)+"
)
_FILLER = re.compile(
    r"(?:que|cual|quien|como|cuando|cuanto|donde|dice\w*|pone|hay|hemos|segun|busca\w*|sobre|el|la|los|las|en|de|del|"
    r"un|una|se|es|son)"
)


def _keywords(r: Reading) -> str:
    """Las palabras que importan, tal como se han escrito."""
    words = re.findall(r"[\w%€.-]*\w[\w%€-]*", r.raw)
    kept = [w for w in words if not _FILLER.fullmatch(normalize(w))]
    return " ".join(kept or words)[:300].strip() or r.text[:300]


def _one_task(r: Reading) -> Plan | None:
    """«¿Cómo va D1?», «¿quién lleva la pasarela de pagos?»."""
    if r.task is None or r.has(r"tareas|riesgos?|decision\w*|incidencias?|documentos?|actas?"):
        return None
    if (
        not r.has(r"como|quien|cuando|que|estado|va|esta|lleva|tarea|cuanto")
        and len(r.text.split()) > 5
    ):
        return None
    args = {**r.scope, "filter": "all", "text": r.task.task_id}
    return Plan(
        (Step("list_tasks", args, skip=1),),
        (f"¿Y si se retrasa {r.task.task_id} una semana?", "¿Qué tareas están bloqueadas?"),
    )


def _span(r: Reading, chosen: str | None) -> int | None:
    """Días que abarca «esta semana», «este mes» o «los próximos 10 días»."""
    if chosen not in ("due_soon", "done_recently"):
        return None
    ahead = chosen == "due_soon"
    if r.has("hoy"):
        return 0
    if r.has("manana" if ahead else "ayer"):
        return 1
    if r.has(r"proxima semana|semana que viene"):
        return 13 - r.today.weekday()
    if r.has("semana pasada"):
        return 7 + r.today.weekday()
    if r.has(r"(?:esta )?semana"):
        return 6 - r.today.weekday() if ahead else max(1, r.today.weekday())
    if r.has(r"(?:este )?mes"):
        last = calendar.monthrange(r.today.year, r.today.month)[1]
        return last - r.today.day if ahead else max(1, r.today.day - 1)
    days = spanish.duration(r.text)
    return min(180, days) if days else None


_KINDS = (
    ("decision", r"decision\w*|decidir"),
    ("issue", r"incidencias?"),
    ("change", r"cambios?"),
    ("risk", r"riesgos?"),
    ("task", r"tareas?"),
)


def _mine(r: Reading) -> Plan | None:
    """«¿Qué tengo pendiente?», «mis tareas», «¿por dónde empiezo?»."""
    if r.people:
        return None
    is_mine = r.has(
        r"mi trabajo|mis (?:tareas|pendientes|decisiones|riesgos|incidencias|asuntos|cambios)|"
        r"mi (?:dia|agenda|resumen del dia|lista)|me toca|me tocan|a mi nombre|asignad[oa]s? a mi|"
        r"por donde empiezo|que hago(?: hoy| ahora)?|(?:que )?tengo que hacer|debo hacer"
    )
    if not is_mine and not (
        r.has(r"tengo")
        and r.has(r"pendientes?|vencid[oa]s?|hoy|semana|tareas?|decision\w*|incidencias?|riesgos?")
    ):
        return None
    kind = next((name for name, pattern in _KINDS if r.has(pattern)), "all")
    scope = r.scope if r.is_named else {}
    return Plan(
        (Step("get_my_work", {**scope, "kind": kind}),),
        ("¿Qué es lo más urgente?", "¿Qué ha cambiado esta semana?"),
    )


def _tasks(r: Reading) -> Plan | None:
    filters = (
        ("blocked", r"bloquead[oa]s?|bloqueos?|parad[oa]s?|atascad[oa]s?"),
        ("overdue", r"vencid[oa]s?|atrasad[oa]s?|retrasad[oa]s?|fuera de plazo|tarde"),
        ("unassigned", r"sin (?:responsable|asignar|dueno)|no tienen? (?:responsable|dueno)|nadie"),
        ("critical", r"rutas? criticas?|camino critico|criticas?"),
        ("due_soon", r"vence\w*|proxim[oa]s?|esta semana|proximos dias"),
        (
            "done_recently",
            r"(?:termin|cerr|complet|acab)(?:ad[oa]s?|amos|aron|o)|hech[oa]s?|hicimos",
        ),
        ("in_progress", r"en curso|en marcha"),
        ("open", r"pendientes?|abiert[oa]s?|queda\w*"),
    )
    about = r.has(r"tareas?|trabajos?|actividad\w*|entregas?")
    if not about and r.has(r"decision\w*|incidencias?|riesgos?|hitos?|cambios?"):
        return None
    chosen = next((name for name, pattern in filters if r.has(pattern)), None)
    strong = chosen in ("blocked", "unassigned", "critical", "overdue") or (
        chosen == "due_soon" and r.has(r"vence\w*") and not r.has(_PAPERS)
    )
    person = r.people and r.has(r"tiene|lleva|hace|pendiente|trabaja\w*|ocup\w*|tareas?")
    if not (about or strong or person):
        return None
    args: dict[str, Any] = {**r.scope, "filter": chosen or "open"}
    if r.people:
        args["owner"] = r.people[0]
    if (span := _span(r, chosen)) is not None:
        args["within_days"] = span
    follow = {
        "blocked": "¿Qué pasa si se desbloquean?",
        "overdue": "¿Cuándo terminará el proyecto?",
    }
    return Plan(
        (Step("list_tasks", args),),
        (
            follow.get(chosen or "", "¿Qué tareas están vencidas?"),
            "¿Qué es lo más urgente?",
            "Gráfico de tareas por responsable",
        ),
    )


def _forecast(r: Reading) -> Plan | None:
    if not r.has(
        r"cuando (?:\w+ ){0,2}(?:acab|termin|entreg|fin|lanz|sal[ed]|lleg|complet|estar|cerr)\w*|"
        r"fecha de fin|terminara\w*|acabara\w*|llegare\w*|llegamos|a tiempo|pronostico|"
        r"prediccion|prevision|retrasos?|retrasara\w*|plazos?"
    ):
        return None
    if r.item is None:
        return Plan((Step("get_portfolio"), Step("create_chart", {"library": "delay_trend"}, 0)))
    return Plan(
        (Step("get_delay_prediction", r.scope),),
        (
            "¿Qué tareas están en la ruta crítica?",
            "¿Qué pasa si añadimos una persona?",
            "¿Cómo ha evolucionado la probabilidad de retraso?",
        ),
    )


def _trend(r: Reading) -> Plan | None:
    if not r.has(r"evolucion\w*|tendencias?|historico|ha (?:subido|bajado|mejorado|empeorado)"):
        return None
    kpi = _kpi(r) or r.kpis["progress"]
    chart = {
        "type": "line",
        "dataset": "history",
        "x": {"field": "date"},
        "measures": [{"kpi": kpi.key}],
    }
    projects = [r.project] if r.project else []
    return Plan(
        (
            Step("get_metric_trend", {**r.scope, "metric": kpi.key}),
            Step("create_chart", {"spec": chart, "projects": projects}, stop=0),
        ),
        ("¿Qué alertas hay abiertas?", "¿Qué ha cambiado esta semana?"),
    )


_KPI_WORDS = {
    "progress": r"avance|progreso|completado",
    "delay_probability": r"(?:probabilidad|riesgo) de retraso|retrasos?",
    "budget_used": r"gasto|coste",
}


def _kpi(r: Reading) -> Kpi | None:
    for key, pattern in _KPI_WORDS.items():
        if key in r.kpis and r.has(pattern):
            return r.kpis[key]
    words = set(terms(r.text))
    named = [k for k in r.kpis.values() if (name := set(terms(k.name))) and name <= words]
    if named:
        return max(named, key=lambda k: len(k.name))
    return next((k for w in r.text.split() if (k := find_kpi(r.kpis, w)) and k.key == w), None)


def _kpis(r: Reading) -> Plan | None:
    kpi = _kpi(r)
    general = r.has(r"kpis?|indicador\w*|metricas?")
    if not general and (kpi is None or not r.has(r"cual\w*|cuanto|valor|como|que|es|esta")):
        return None
    args = {**r.scope, "names": [kpi.key]} if kpi and not general else r.scope
    question = f"¿Cómo ha evolucionado {kpi.name}?" if kpi else "¿Cómo ha evolucionado el SPI?"
    return Plan((Step("get_kpis", args),), (question, "¿Qué es lo más urgente?"))


def _finance(r: Reading) -> Plan | None:
    if not r.has(
        r"presupuestos?|gast\w+|costes?|costara\w*|cuesta|dinero|euros|evm|valor ganado|"
        r"sobrecostes?|economic\w*|financier[oa]s?"
    ):
        return None
    if r.item is None:
        return Plan((Step("create_chart", {"library": "budget_by_project"}),))
    return Plan(
        (
            Step("get_finance", r.scope),
            Step("create_chart", {"library": "budget_by_category", "projects": [r.project]}, 0),
        ),
        ("¿Cómo ha evolucionado el CPI?", "¿Qué cambios de alcance hay?"),
    )


def _team(r: Reading) -> Plan | None:
    if not r.has(
        r"equipos?|cargas?|cargad[oa]s?|sobrecargad[oa]s?|saturad[oa]s?|ausencias?|"
        r"vacaciones|disponib\w*|ocupad[oa]s?|capacidad|"
        r"quien (?:esta|puede|trabaja|tiene|lleva|queda|falta|se va)"
    ):
        return None
    args = {**r.scope, **({"person": r.people[0]} if r.people else {})}
    steps = [Step("get_team_load", args)]
    if r.item is not None and not r.people:
        steps.append(Step("create_chart", {"library": "workload", "projects": [r.project]}, 0))
    return Plan(tuple(steps), ("¿Qué tareas no tienen responsable?", "¿Qué es lo más urgente?"))


def _risks(r: Reading) -> Plan | None:
    if not r.has(r"riesgos?|amenazas?"):
        return None
    args = {
        **r.scope,
        "only_high": r.has(r"alt[oa]s?|grav\w+|critic[oa]s?|importantes?|principales"),
        "without_plan": r.has(r"sin (?:plan|mitiga\w*)|no tienen? (?:plan|mitiga\w*)"),
    }
    return Plan(
        (Step("list_risks", args),),
        ("Matriz de riesgos en un gráfico", "¿Qué riesgos no tienen plan?"),
    )


def _register(r: Reading) -> Plan | None:
    kinds = (
        ("DECISION", r"decision\w*"),
        ("ISSUE", r"incidencias?|problemas?|errores"),
        ("CHANGE", r"cambios? de alcance|peticion\w*|solicitud\w* de cambio|cambios?"),
    )
    kind = next((k for k, pattern in kinds if r.has(pattern)), None)
    if kind is None or r.has(r"que ha cambiado|cambiado"):
        return None
    args = {**r.scope, "kind": kind, "only_open": not r.has(r"tod[oa]s|cerrad[oa]s|historico")}
    if r.has(r"vencid[oa]s?|fuera de plazo|atrasad[oa]s?"):
        args["only_overdue"] = True
    return Plan((Step("list_register", args),), ("¿Qué es lo más urgente?", "¿Qué riesgos hay?"))


def _changes(r: Reading) -> Plan | None:
    if not r.has(
        r"cambiado|novedades?|nuevo|ultim[oa]s? (?:dias?|semanas?|mes)|(?:esta|la) semana|"
        r"semana pasada|ayer|este mes|ha (?:pasado|ocurrido|habido)"
    ):
        return None
    days = 14 if r.has(r"dos semanas|quincena") else 30 if r.has(r"mes") else 7
    return Plan(
        (Step("get_recent_changes", {**r.scope, "days": days}),),
        (
            "¿Qué es lo más urgente?",
            "¿Cómo ha evolucionado el avance?",
            *(("Prepara el informe semanal",) if r.can_write else ()),
        ),
    )


def _goals(r: Reading) -> Plan | None:
    # «El objetivo del SPI» es otra cosa: el valor que ese KPI debería tener.
    if not r.has(r"okrs?|objetivos|resultados? clave") or r.has(r"kpis?|indicador\w*|metricas?"):
        return None
    return Plan(
        (Step("get_goals", r.scope),),
        ("¿Qué es lo más urgente?", "¿Cómo ha evolucionado la probabilidad de retraso?"),
    )


def _milestones(r: Reading) -> Plan | None:
    if not r.has(r"hitos?"):
        return None
    pending = not r.has(r"cumplid[oa]s?|tod[oa]s")
    return Plan(
        (Step("list_milestones", {**r.scope, "pending_only": pending}),),
        ("¿Cuándo terminará el proyecto?", "¿Qué tareas están en la ruta crítica?"),
    )


def _alerts(r: Reading) -> Plan | None:
    if not r.has(r"alertas?|avisos?|senales"):
        return None
    return Plan((Step("list_early_warnings", r.scope),), ("¿Qué es lo más urgente?",))


def _similar(r: Reading) -> Plan | None:
    if not r.has(r"parecid[oa]s?|similar\w*|se parece\w*"):
        return None
    return _ask_project(r) if r.item is None else Plan((Step("find_similar_projects", r.scope),))


def _attention(r: Reading) -> Plan | None:
    if not r.has(
        r"urgente\w*|priorid\w+|atencion|preocup\w+|hacer|hago|importante|hoy|problemas?|"
        r"recomiend\w+|siguiente paso|foco|empiezo|mal"
    ):
        return None
    return Plan(
        (Step("get_attention", r.scope),),
        ("¿Qué alertas hay abiertas?", "¿Quién está más cargado?"),
    )


def _status(r: Reading) -> Plan | None:
    if not r.has(
        r"como (?:va|van|esta|estan|vamos|marcha)|estado|situacion|resumen|resume\w*|salud|"
        r"que tal|proyectos?|cartera|compara\w*|peor\w*|mejor\w*|va|van|informe"
    ) and not (r.is_named and len(r.text.split()) <= 5):
        return None
    if r.item is None:
        return Plan(
            (Step("get_portfolio"), Step("create_chart", {"library": "budget_by_project"}, 0))
            if r.has(r"compara\w*")
            else (Step("get_portfolio"),),
            ("¿Qué es lo más urgente?", "¿Qué alertas hay abiertas?", "¿Quién está más cargado?"),
        )
    return Plan(
        (
            Step("get_project_health", r.scope, stop=5),
            Step("get_delay_prediction", r.scope, stop=2),
        ),
        ("¿Qué es lo más urgente?", "¿Qué ha cambiado esta semana?", "¿Cómo va el presupuesto?"),
    )


def _small_talk(r: Reading) -> Plan | None:
    if r.has(r"ayuda|que (?:puedes|sabes) hacer|que haces|como funcionas|quien eres"):
        return Plan(say=CAPABILITIES, follow_ups=STARTERS)
    if len(r.text.split()) <= 4:
        if r.has(r"hola|buen[oa]s(?: dias| tardes| noches)?"):
            return Plan(say="Hola. ¿Qué quieres saber de tus proyectos?", follow_ups=STARTERS)
        if r.has(r"gracias|perfecto|genial|vale"):
            return Plan(say="De nada. Aquí sigo si necesitas algo más.")
    return None


# De lo más concreto a lo más general: gana la primera que reconoce la pregunta.
_RULES: tuple[Callable[[Reading], Plan | None], ...] = (
    _small_talk,
    _routine,
    _propose,
    _report,
    _simulate,
    _replan,
    _baseline,
    _goals,
    _chart,
    _trend,
    _similar,
    _alerts,
    _milestones,
    _mine,
    _risks,
    _tasks,
    _changes,
    _register,
    _documents,
    _one_task,
    _team,
    _finance,
    _forecast,
    _attention,
    _kpis,
    _status,
)


def plan_answer(reading: Reading) -> Plan:
    for rule in _RULES:
        if (plan := rule(reading)) is not None:
            return plan
    # Quizá la respuesta esté escrita en un documento.
    search = Step("search_documents", {**reading.scope, "query": _keywords(reading)}, 3)
    return Plan((search,), is_guess=True)


NOT_UNDERSTOOD = (
    "No he sabido interpretar la pregunta. Este motor reconoce preguntas concretas sobre el "
    "estado, las tareas, las fechas, los riesgos, el presupuesto, el equipo y los documentos."
)
