"""Catálogo cerrado de herramientas del copiloto (docs/02 §2.2, ADR-009).

Todas leen y ninguna escribe. Quién pregunta lo pone el servidor, no el modelo, y
un proyecto que no esté entre los suyos no existe para ninguna herramienta.

Cada resultado trae sus conclusiones ya redactadas y con evidencia. El motor local
las muestra tal cual; un modelo de lenguaje las cita o las combina.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.auth.deps import Principal
from app.charts.result import ChartData
from app.charts.rows import display_names
from app.charts.spec import ChartError, ChartSpec
from app.context import AppContext
from app.errors import AppError
from app.intelligence.analysis import ProjectAnalysis
from app.intelligence.evidence import EvidenceLedger
from app.intelligence.rag.search import normalize
from app.intelligence.whatif.engine import ScenarioError
from app.llm.base import ToolSpec
from app.models import Project, ProjectSnapshot
from app.schemas.domain import ClaimType
from app.services.projects import analyze_projects
from app.services.snapshots import load_history
from app.services.workspace import WorkspaceSettings

# Todos los proyectos visibles, escrito así por quien llama a la herramienta.
ALL = "*"
# El gráfico por el que se pregunta, escrito así donde va la clave de uno de la galería.
ASKED_CHART = "actual"
# Elementos que caben en un listado. El total se dice siempre.
MAX_ROWS = 15
_MAX_OUTPUT = 16_000

# Pantalla del proyecto donde se comprueba cada bloque de datos.
_VIEWS = {
    "project_plan": "plan",
    "risks": "register",
    "register": "register",
    "resources": "team",
    "budget": "finance",
}


class ToolInputError(ValueError):
    """La llamada no se puede atender. El texto lo lee el modelo, para corregirse."""


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectArgs(ToolArgs):
    project: str | None = Field(
        default=None, description="Código o nombre del proyecto. Sin valor, el que está abierto."
    )


class ScopeArgs(ToolArgs):
    project: str | None = Field(
        default=None,
        description="Código o nombre del proyecto. Sin valor, el que está abierto o, si no hay "
        "ninguno, todos. «*» para todos.",
    )


@dataclass(frozen=True, slots=True)
class Place:
    """Dónde se comprueba un dato: lo que dice la cita y adónde lleva."""

    label: str
    link: str | None = None
    system: str = "app"
    kind: str = "record"
    document: str | None = None
    modified_at: dt.datetime | None = None
    model_id: str | None = None
    model_version: str | None = None


@dataclass(frozen=True, slots=True)
class Finding:
    """Conclusión redactada, con la evidencia que la sostiene."""

    text: str
    claim_type: ClaimType
    evidence_ids: tuple[str, ...]


def compact(body: dict[str, Any]) -> str:
    """JSON que lee un modelo, recortado para que una lista no agote su contexto."""
    text = json.dumps(body, ensure_ascii=False, default=str, separators=(",", ":"))
    if len(text) <= _MAX_OUTPUT:
        return text
    note = "Omitido por tamaño. Acota la consulta para ver el detalle."
    shorter = {**body, "data": note}
    return json.dumps(shorter, ensure_ascii=False, default=str, separators=(",", ":"))


@dataclass(slots=True)
class ToolOutput:
    findings: list[Finding] = field(default_factory=list)
    # Detalle para el modelo, con la evidencia que lo respalda. No se muestra.
    data: Any = None
    data_evidence: str | None = None

    def for_model(self) -> str:
        body: dict[str, Any] = {
            "findings": [
                {
                    "text": f.text,
                    "claim_type": f.claim_type.value,
                    "evidence_ids": list(f.evidence_ids),
                }
                for f in self.findings
            ]
        }
        if self.data is not None:
            body |= {"data": self.data, "data_evidence_id": self.data_evidence}
        return compact(body)


@dataclass(frozen=True, slots=True)
class ChartItem:
    id: str
    spec: ChartSpec
    data: ChartData
    # Vacío = todos los proyectos visibles.
    project_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True, slots=True)
class AskedChart:
    """El gráfico que tiene delante quien pregunta."""

    spec: ChartSpec
    # Vacío = todos los proyectos visibles.
    projects: tuple[Project, ...] = ()


@dataclass(frozen=True, slots=True)
class Scoped:
    """Un proyecto autorizado con su análisis de hoy."""

    project: Project
    analysis: ProjectAnalysis

    @property
    def name(self) -> str:
        return self.project.name

    @property
    def currency(self) -> str:
        return self.project.currency

    def at(self, source: str, key: str | None = None) -> Place:
        """Lugar de un dato del proyecto: «PORTAL · Plan › D1»."""
        ref = self.analysis.data.source(source)
        query = f"?item={key}" if key else ""
        return Place(
            label=f"{self.project.code} · {ref.locate(key)}",
            link=f"/projects/{self.project.id}/{_VIEWS[source]}{query}",
            system=ref.system,
            kind=ref.kind,
            modified_at=ref.modified_at,
        )

    def view(self, label: str, path: str = "") -> Place:
        """Lugar de algo que calcula el sistema: el estado, un KPI o el pronóstico."""
        suffix = f"/{path}" if path else ""
        return Place(
            f"{self.project.code} · {label}", f"/projects/{self.project.id}{suffix}", kind="engine"
        )

    def forecast_place(self) -> Place:
        forecast = self.analysis.forecast
        place = self.view("Pronóstico", "forecast")
        if forecast is None:
            return place
        return Place(
            label=place.label,
            link=place.link,
            kind="model",
            model_id=forecast.model_id,
            model_version=forecast.model_version,
        )


PORTFOLIO = Place("Cartera", "/", kind="engine")


class Toolbox:
    """Estado de una respuesta: qué se puede consultar y qué se ha encontrado."""

    def __init__(
        self,
        context: AppContext,
        principal: Principal,
        projects: Sequence[Project],
        *,
        focus: Project | None = None,
        asked: AskedChart | None = None,
    ) -> None:
        self.context = context
        self.principal = principal
        self.projects = tuple(projects)
        self.focus = focus
        self.asked = asked
        self.names = display_names(projects)
        self.settings = WorkspaceSettings.of(principal.tenant)
        self.today = context.today()
        self.ledger = EvidenceLedger()
        self.charts: list[ChartItem] = []
        self.proposals: list[Any] = []
        self.excerpts = 0

    # ── Alcance ─────────────────────────────────────────────────────────
    def find(self, reference: str) -> Project:
        """Solo busca entre los proyectos autorizados: los demás no existen."""
        wanted = normalize(reference).strip()
        candidates = (
            [p for p in self.projects if normalize(p.code) == wanted],
            [p for p in self.projects if normalize(p.name) == wanted],
            [p for p in self.projects if wanted and wanted in normalize(p.name)],
        )
        for matches in candidates:
            if len(matches) == 1:
                return matches[0]
        available = ", ".join(f"{p.code} ({p.name})" for p in self.projects[:40]) or "ninguno"
        raise ToolInputError(
            f"«{reference}» no existe o esta persona no tiene acceso. Disponibles: {available}."
        )

    def one(self, reference: str | None) -> Project:
        if reference and reference != ALL:
            return self.find(reference)
        if self.focus is not None:
            return self.focus
        if len(self.projects) == 1:
            return self.projects[0]
        raise ToolInputError("Indica de qué proyecto se trata.")

    def some(self, reference: str | None) -> tuple[Project, ...]:
        if reference == ALL or (not reference and self.focus is None):
            return self.projects
        return (self.one(reference),)

    async def load(self, projects: Sequence[Project]) -> list[Scoped]:
        # Sesión propia: las herramientas se ejecutan a la vez y una sesión no
        # admite consultas simultáneas.
        async with self.context.db.sessions() as db:
            analyses = await analyze_projects(self.context, db, self.principal.tenant, projects)
        return [Scoped(p, analyses[p.id]) for p in projects]

    async def load_one(self, reference: str | None) -> Scoped:
        return (await self.load([self.one(reference)]))[0]

    async def history(self, projects: Sequence[Project]) -> dict[uuid.UUID, list[ProjectSnapshot]]:
        async with self.context.db.sessions() as db:
            return await load_history(db, [p.id for p in projects], before=self.today)

    # ── Evidencia ───────────────────────────────────────────────────────
    def say(
        self, text: str, place: Place, claim: ClaimType = ClaimType.FACT, *, value: Any = None
    ) -> Finding:
        """Frase con su evidencia: lo que se afirma es exactamente lo que consta."""
        evidence = self.ledger.record(
            claim_type=claim,
            source_system=place.system,
            source_kind=place.kind,
            summary=text,
            document=place.document,
            locator=place.label,
            document_path=place.link,
            modified_at=place.modified_at,
            model_id=place.model_id,
            model_version=place.model_version,
            value=None if value is None else {"data": value},
        )
        return Finding(text, claim, (evidence.evidence_id,))

    def listing(
        self, lead: str, place: Place, data: Any, claim: ClaimType = ClaimType.FACT
    ) -> ToolOutput:
        """Resultado con una frase que resume y el detalle que la respalda."""
        first = self.say(lead, place, claim, value=data)
        return ToolOutput([first], data, first.evidence_ids[0])

    def subject(self, projects: Sequence[Project]) -> str:
        """«en Portal de clientes» o «en los 7 proyectos»."""
        if len(projects) == 1:
            return f"en {projects[0].name}"
        return f"en los {len(projects)} proyectos" if projects else "en ningún proyecto"


Args = TypeVar("Args", bound=ToolArgs)
Runner = Callable[[Toolbox, Args], Awaitable[ToolOutput]]


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    # Qué está haciendo, para mostrarlo mientras trabaja.
    label: str
    description: str
    args: type[ToolArgs]
    run: Callable[[Toolbox, Any], Awaitable[ToolOutput]]

    def spec(self) -> ToolSpec:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        schema.pop("description", None)
        return ToolSpec(self.name, self.description, schema)


TOOLS: dict[str, Tool] = {}


def tool(
    name: str, label: str, description: str, args: type[Args]
) -> Callable[[Runner[Args]], Runner[Args]]:
    """Da de alta una herramienta. El catálogo se cierra al importar el paquete."""

    def register(function: Runner[Args]) -> Runner[Args]:
        TOOLS[name] = Tool(name, label, " ".join(description.split()), args, function)
        return function

    return register


def _explain(exc: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(p) for p in e['loc']) or 'entrada'}: {e['msg']}" for e in exc.errors()[:4]
    ]
    return "Argumentos no válidos. " + "; ".join(problems)


async def call_tool(box: Toolbox, name: str, arguments: Mapping[str, Any]) -> ToolOutput:
    """Valida y ejecuta. Cualquier motivo para no hacerlo sale como `ToolInputError`."""
    found = TOOLS.get(name)
    if found is None:
        raise ToolInputError(f"La herramienta «{name}» no existe.")
    try:
        args = found.args.model_validate(dict(arguments))
    except ValidationError as exc:
        raise ToolInputError(_explain(exc)) from exc
    try:
        return await found.run(box, args)
    except (ScenarioError, ChartError) as exc:
        raise ToolInputError(str(exc)) from exc
    except AppError as exc:
        raise ToolInputError(exc.message) from exc
