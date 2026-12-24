"""Lo que el copiloto prepara para la persona: gráficos y cambios por confirmar."""

from __future__ import annotations

from functools import lru_cache

import anyio.to_thread
from pydantic import Field, model_validator

from app.assistant.proposals import Proposal, ProposalItem, UpdateTask, describe
from app.assistant.toolbox import (
    ALL,
    ChartItem,
    Place,
    ProjectArgs,
    ToolArgs,
    Toolbox,
    ToolInputError,
    ToolOutput,
    tool,
)
from app.assistant.tools.status import RECOMMENDATION
from app.authz.projects import can_edit
from app.charts.describe import compact_rows, describe_chart
from app.charts.engine import run_chart
from app.charts.fields import datasets
from app.charts.library import chart_library
from app.charts.spec import ChartSpec
from app.intelligence.kpi.catalog import builtin_kpis
from app.models import Project
from app.services.charts import chart_source

MAX_CHARTS = 4
MAX_PROPOSALS = 10


@lru_cache(maxsize=1)
def chart_guide() -> str:
    """Catálogo de datos en una forma compacta, para la descripción de la herramienta."""
    gallery = "; ".join(f"{c.key} = {c.name}" for c in chart_library().values())
    sets = []
    for dataset in datasets().values():
        fields = []
        for field in dataset.fields.values():
            if field.is_metric:
                continue
            detail = "|".join(field.options) if field.kind == "enum" else field.kind
            fields.append(f"{field.key}({detail})")
        extra = " + todas las métricas y KPIs" if dataset.has_metrics else ""
        sets.append(f"{dataset.key} [{dataset.description}]: {', '.join(fields)}{extra}")
    kpis = ", ".join(f"{k.key} ({k.name})" for k in builtin_kpis().values())
    return (
        f"Galería (library): {gallery}. "
        "Gráfico propio (spec): elige un dataset, un campo para x, otro opcional para series y "
        "las medidas: {agg:'count'} cuenta registros, {field, agg} agrega un número y {kpi} usa "
        "un KPI. Evolución en el tiempo de métricas o KPIs: dataset history con x=date. "
        f"Conjuntos y campos: {' / '.join(sets)}. KPIs: {kpis}."
    )


class ChartArgs(ToolArgs):
    library: str | None = Field(default=None, description="Clave de un gráfico de la galería.")
    spec: ChartSpec | None = Field(default=None, description="Definición de un gráfico propio.")
    projects: list[str] = Field(
        default_factory=list,
        max_length=40,
        description="Códigos de proyecto. Vacío = el que está abierto o, si no hay, todos. "
        "['*'] = todos.",
    )

    @model_validator(mode="after")
    def _one_source(self) -> ChartArgs:
        if (self.library is None) == (self.spec is None):
            raise ValueError("Indica library o spec, uno de los dos.")
        return self


def _chart_projects(box: Toolbox, references: list[str]) -> tuple[Project, ...]:
    if references == [ALL] or (not references and box.focus is None):
        return ()
    return tuple(box.one(r) for r in references) if references else (box.one(None),)


@tool(
    "create_chart",
    "Preparando un gráfico",
    f"""Dibuja un gráfico con los datos reales y lo muestra junto a la respuesta; quien pregunta
    puede guardarlo en un panel o en un informe. Úsala cuando pidan un gráfico o cuando se
    entienda mejor así. {chart_guide()}""",
    ChartArgs,
)
async def create_chart(box: Toolbox, args: ChartArgs) -> ToolOutput:
    if len(box.charts) >= MAX_CHARTS:
        raise ToolInputError("Ya hay bastantes gráficos en esta respuesta.")
    if args.library is not None:
        chosen = chart_library().get(args.library)
        if chosen is None:
            raise ToolInputError(f"No existe el gráfico «{args.library}» en la galería.")
        spec = chosen.spec
    else:
        assert args.spec is not None
        spec = args.spec
    projects = _chart_projects(box, args.projects)
    ids = tuple(p.id for p in projects)
    async with box.context.db.sessions() as db:
        source = await chart_source(box.context, db, box.principal, ids or None)
    data = await anyio.to_thread.run_sync(run_chart, spec, source)
    link = f"/projects/{ids[0]}" if len(ids) == 1 else "/dashboards"
    scope = ", ".join(p.code for p in projects) or "Cartera"
    out = box.listing(
        describe_chart(data),
        Place(f"{scope} · {data.source}", link, kind="chart"),
        compact_rows(data),
        data.claim,
    )
    if data.is_empty:
        return out
    box.charts.append(ChartItem(f"chart_{len(box.charts) + 1}", spec, data, ids))
    return out


class ProposeArgs(ProjectArgs):
    items: list[ProposalItem] = Field(min_length=1, max_length=MAX_PROPOSALS)


@tool(
    "propose_changes",
    "Preparando una propuesta",
    """Prepara altas o cambios para que quien pregunta los confirme en pantalla: tareas, riesgos,
    incidencias, cambios y decisiones. No modifica nada por sí sola. Úsala solo si lo piden, y
    no des el cambio por hecho.""",
    ProposeArgs,
)
async def propose_changes(box: Toolbox, args: ProposeArgs) -> ToolOutput:
    if len(box.proposals) + len(args.items) > MAX_PROPOSALS:
        raise ToolInputError("Son demasiadas propuestas para una sola respuesta.")
    item = await box.load_one(args.project)
    async with box.context.db.sessions() as db:
        if item.project.archived_at or not await can_edit(db, box.principal, item.project.id):
            raise ToolInputError(
                f"Quien pregunta solo tiene permiso de lectura en {item.name}: no se puede "
                "proponer ningún cambio."
            )
    known = {t.task_id for t in item.analysis.data.tasks}
    for change in args.items:
        cited = {change.task} if isinstance(change, UpdateTask) else set()
        cited |= set(getattr(change.body, "depends_on", None) or ())
        missing = sorted(cited - known)
        if missing:
            raise ToolInputError(f"No existe la tarea «{missing[0]}» en {item.name}.")
        if isinstance(change, UpdateTask) and not change.body.model_fields_set:
            raise ToolInputError("Indica qué campo de la tarea cambia.")
    out = ToolOutput()
    for change in args.items:
        title, details = describe(change, item.analysis, item.currency)
        proposal = Proposal(
            id=f"p{len(box.proposals) + 1}",
            project_id=item.project.id,
            project=item.name,
            title=title,
            details=details,
            item=change,
        )
        box.proposals.append(proposal)
        fields = "; ".join(f"{name.lower()}, {value}" for name, value in details[:4])
        out.findings.append(
            box.say(
                f"{title} en {item.name}{f': {fields}' if fields else ''}. Revísalo y confírmalo "
                "para que se aplique.",
                item.view("Propuesta"),
                RECOMMENDATION,
                value=details,
            )
        )
    return out
