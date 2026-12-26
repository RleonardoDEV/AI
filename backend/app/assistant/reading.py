"""La pregunta, leída: de qué proyecto se habla, de quién y de qué tarea.

Es lo que comparten las reglas del motor incluido, con lo que devuelven: un plan de
consultas. Aquí no se decide qué responder.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app import formatting as fmt
from app.assistant.toolbox import ALL, AskedChart, Scoped, Toolbox
from app.assistant.tools.figures import find_kpi
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.rag.search import normalize, terms
from app.models import Project
from app.schemas.domain import TaskRow
from app.services.kpis import workspace_kpis

# Lo que va entre comillas es un nombre: ahí dentro no se busca ninguna orden.
QUOTED = r"[«\"“]([^»\"”]+)[»\"”]"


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


def has(pattern: str, text: str) -> bool:
    return re.search(rf"\b(?:{pattern})\b", text) is not None


def quoted(raw: str) -> str | None:
    """El primer nombre entre comillas."""
    match = re.search(QUOTED, raw)
    return match[1].strip() if match else None


def fold(raw: str) -> str:
    """Sin acentos ni mayúsculas y con la misma longitud: lo que se encuentra aquí está en
    el mismo sitio del original."""
    text = normalize(raw)
    return text if len(text) == len(raw) else raw.lower()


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
    # El gráfico que se tiene delante, cuando se pregunta por él.
    chart: AskedChart | None = None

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


def mentioned_people(text: str, scoped: Sequence[Scoped]) -> list[str]:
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


def mentioned_task(raw: str, item: Scoped | None) -> TaskRow | None:
    if item is None:
        return None
    text = normalize(raw)
    for task in item.analysis.data.tasks:
        key = normalize(task.task_id)
        named = re.search(rf"\b{task.task_id}\b", raw) if key in _WORDS else None
        if named or (key not in _WORDS and has(re.escape(key), text)):
            return task
        if normalize(task.task) in text:
            return task
    alike = similar_tasks(text, item)
    return alike[0] if len(alike) == 1 else None


def similar_tasks(text: str, item: Scoped) -> list[TaskRow]:
    """Las abiertas que más se parecen: con la mitad de las palabras del título basta."""
    words = set(terms(text))
    scored = []
    for task in item.analysis.data.tasks:
        title = set(terms(task.task))
        shared = len(title & words)
        if shared and shared >= len(title) / 2 and task.is_open:
            scored.append(((shared, shared / len(title)), task))
    best = max((score for score, _ in scored), default=None)
    return [task for score, task in scored if score == best]


def misspelt_tasks(name: str, item: Scoped) -> list[TaskRow]:
    """Las abiertas que se escriben casi igual: «Desarrolo» es «Desarrollo»."""
    titles = {normalize(t.task): t for t in item.analysis.data.tasks if t.is_open}
    return [titles[t] for t in difflib.get_close_matches(normalize(name), titles, cutoff=0.75)]


def _owner_of(name: str | None, scoped: Sequence[Scoped]) -> Scoped | None:
    """El único proyecto que tiene una tarea con ese nombre."""
    wanted = normalize(name or "")
    found = [i for i in scoped if any(normalize(t.task) == wanted for t in i.analysis.data.tasks)]
    return found[0] if wanted and len(found) == 1 else None


# ── KPIs ────────────────────────────────────────────────────────────────────
_KPI_WORDS = {
    "progress": r"avance|progreso|completado",
    "delay_probability": r"(?:probabilidad|riesgo) de retraso|retrasos?",
    "budget_used": r"gasto|coste",
}


def kpi_quoted(r: Reading) -> Kpi | None:
    """El KPI escrito entre comillas, con su nombre exacto."""
    return _kpi_called(r.kpis, name) if (name := quoted(r.raw)) else None


def kpi_in(r: Reading) -> Kpi | None:
    """El KPI del que se habla, por su nombre, su clave o como se le suele llamar."""
    if exact := kpi_quoted(r):
        return exact
    for key, pattern in _KPI_WORDS.items():
        if key in r.kpis and r.has(pattern):
            return r.kpis[key]
    words = set(terms(r.text))
    named = [k for k in r.kpis.values() if (own := set(terms(k.name))) and own <= words]
    if named:
        return max(named, key=lambda k: len(k.name))
    return next((k for w in r.text.split() if (k := find_kpi(r.kpis, w)) and k.key == w), None)


def _kpi_called(kpis: Mapping[str, Kpi], name: str) -> Kpi | None:
    wanted = normalize(name)
    return next((k for k in kpis.values() if normalize(k.name) == wanted), None)


# ── Leer ────────────────────────────────────────────────────────────────────
def plain(raw: str) -> str:
    """Sin acentos, signos de apertura ni comillas: donde buscan los patrones."""
    text = re.sub(r"[¿?¡!«»\"“”]", " ", normalize(raw))
    return re.sub(r"\s+", " ", text).strip()


async def read(box: Toolbox, question: str) -> Reading:
    text = plain(question)
    project = named = mentioned_project(text, box.projects)
    wants_all = has(r"todos los proyectos|cartera|portfolio|mis proyectos|los proyectos", text)
    if project is None and box.asked is not None and len(box.asked.projects) == 1:
        project = box.asked.projects[0]
    elif project is None and not wants_all:
        project = box.focus or (box.projects[0] if len(box.projects) == 1 else None)
    scoped = await box.load((project,) if project else box.projects)
    item = scoped[0] if project else None
    if item is None and (owner := _owner_of(quoted(question), scoped)):
        # «Marca «Carga de saldos» como terminada»: solo un proyecto tiene esa tarea.
        project, item, scoped = owner.project, owner, [owner]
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
        people=mentioned_people(text, scoped),
        task=mentioned_task(question, item),
        can_write=box.principal.can_write,
        chart=box.asked,
    )


def ask_project(r: Reading, *, is_order: bool = False) -> Plan:
    names = [i.name for i in r.scoped[:3]]
    raw = r.raw.rstrip(" ?.")
    return Plan(
        say="¿De qué proyecto? Dímelo en la pregunta o ábrelo antes de preguntar.",
        follow_ups=tuple(
            f"En {n}, {fmt.lower_first(raw)}" if is_order else f"{raw} en {n}" for n in names
        ),
    )
