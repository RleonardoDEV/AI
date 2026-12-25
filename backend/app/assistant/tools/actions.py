"""Lo que el copiloto prepara para la persona: gráficos y cambios por confirmar."""

from __future__ import annotations

from functools import lru_cache

import anyio.to_thread
from pydantic import Field, ValidationError, model_validator

from app import formatting as fmt
from app.assistant.proposals import (
    CreateReport,
    CreateRoutine,
    ProjectChange,
    Proposal,
    UpdateTask,
    describe,
)
from app.assistant.toolbox import (
    ALL,
    ASKED_CHART,
    PORTFOLIO,
    ChartItem,
    Place,
    ProjectArgs,
    ToolArgs,
    Toolbox,
    ToolInputError,
    ToolOutput,
    tool,
)
from app.assistant.tools.status import FACT, RECOMMENDATION
from app.authz.projects import can_edit
from app.charts.describe import compact_rows, describe_chart
from app.charts.engine import run_chart
from app.charts.fields import datasets
from app.charts.library import LibraryChart, chart_library
from app.charts.spec import ChartSpec
from app.errors import AppError
from app.intelligence.grading import plural
from app.intelligence.kpi.catalog import builtin_kpis
from app.intelligence.routines import describe_action, describe_trigger
from app.models import Project
from app.reports.templates import report_templates
from app.schemas.inputs import Audience, ReportDays, ReportIn, ReportTitle
from app.schemas.routines import Action, RoutineIn, RoutineName, Trigger
from app.services.charts import chart_source
from app.services.kpis import workspace_kpis
from app.services.routines import check_routine, default_name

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
    library: str | None = Field(
        default=None,
        description=f"Clave de un gráfico de la galería, o «{ASKED_CHART}»: el que tiene delante "
        "quien pregunta, si pregunta por uno.",
    )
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


_GALLERY = Place("Galería de gráficos", "/dashboards", kind="engine")


def _in_library(spec: ChartSpec) -> LibraryChart | None:
    """El de la galería que dibuja lo mismo, aunque le hayan cambiado el título."""
    bare = spec.model_copy(update={"title": None})
    return next(
        (c for c in chart_library().values() if c.spec.model_copy(update={"title": None}) == bare),
        None,
    )


def _chosen(box: Toolbox, references: list[str]) -> tuple[Project, ...]:
    """Los proyectos nombrados o el que está abierto. Vacío = todos."""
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
    if args.library == ASKED_CHART and box.asked is not None:
        spec, projects = box.asked.spec, box.asked.projects
    elif args.library is not None:
        chosen = chart_library().get(args.library)
        if chosen is None:
            raise ToolInputError(f"No existe el gráfico «{args.library}» en la galería.")
        spec, projects = chosen.spec, _chosen(box, args.projects)
    else:
        assert args.spec is not None
        spec, projects = args.spec, _chosen(box, args.projects)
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
    if (known := _in_library(spec)) is not None:
        out.findings.append(
            box.say(f"Qué enseña: {fmt.lower_first(known.description)}", _GALLERY, FACT)
        )
    return out


class ProposeArgs(ProjectArgs):
    items: list[ProjectChange] = Field(min_length=1, max_length=MAX_PROPOSALS)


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
    told: list[tuple[str, list[tuple[str, str]]]] = []
    for change in args.items:
        title, details = describe(change, item.analysis.data.tasks, item.currency)
        told.append((title, details))
        proposal = Proposal(
            id=f"p{len(box.proposals) + 1}",
            project_id=item.project.id,
            project=item.name,
            title=title,
            details=details,
            item=change,
        )
        box.proposals.append(proposal)
    if len(told) == 1:
        [(title, details)] = told
        fields = "; ".join(f"{name.lower()}, {value}" for name, value in details[:4])
        text = (
            f"{title} en {item.name}{f': {fields}' if fields else ''}. Revísalo y confírmalo "
            "para que se aplique."
        )
    else:
        # Cada una se ve entera en su ficha: aquí basta con decir cuántas son y qué falta.
        text = (
            f"He preparado {len(told)} cambios en {item.name}. Revísalos y confírmalos para que "
            "se apliquen."
        )
    out.findings.append(box.say(text, item.view("Propuesta"), RECOMMENDATION, value=told))
    return out


def report_guide() -> str:
    """Plantillas disponibles, para la descripción de la herramienta."""
    names = {"project": "un proyecto", "portfolio": "varios"}
    return " ".join(
        f"{t.key} = {t.name} ({' o '.join(names[s] for s in t.scopes)}): {t.description}"
        for t in report_templates().values()
    )


class ReportArgs(ToolArgs):
    template: str = Field(max_length=40, description="Clave de la plantilla.")
    projects: list[str] = Field(
        default_factory=list,
        max_length=40,
        description="Códigos de proyecto. Vacío = el que está abierto o, si no hay, todos. "
        "['*'] = todos.",
    )
    title: ReportTitle | None = Field(default=None, description="Sin valor, el de la plantilla.")
    audience: Audience | None = Field(default=None, description="Para quién es.")
    days: ReportDays | None = Field(
        default=None, description="Días de los que cuenta las novedades."
    )


@tool(
    "propose_report",
    "Preparando un informe",
    f"""Prepara un informe con conclusiones, indicadores y gráficos calculados con los datos de
    hoy. Se crea cuando quien pregunta lo confirma; después puede editarlo y descargarlo en PDF,
    PowerPoint, Word o Excel. Úsala solo si piden un informe o una presentación. Plantillas:
    {report_guide()}""",
    ReportArgs,
)
async def propose_report(box: Toolbox, args: ReportArgs) -> ToolOutput:
    if len(box.proposals) >= MAX_PROPOSALS:
        raise ToolInputError("Son demasiadas propuestas para una sola respuesta.")
    if not box.principal.can_write:
        raise ToolInputError("Quien pregunta solo tiene permiso de lectura: no puede crear nada.")
    if not box.projects:
        raise ToolInputError("Todavía no hay ningún proyecto del que informar.")
    template = report_templates().get(args.template)
    if template is None:
        known = ", ".join(report_templates())
        raise ToolInputError(f"No existe la plantilla «{args.template}». Hay: {known}.")
    projects = tuple(dict.fromkeys(_chosen(box, args.projects)))
    scope = template.scope_for(len(projects))
    if scope is None:
        raise ToolInputError(f"«{template.name}» es para un solo proyecto. Indica cuál.")
    one = projects[0] if scope == "project" else None
    if one is None and len(projects) == 1:
        # Una plantilla de cartera con un proyecto abierto habla de todos.
        projects = ()
    names = ", ".join(p.name for p in projects) or f"Todos ({len(box.projects)})"
    title = args.title or template.title_for(one.name if one else None)
    days = args.days or template.days
    details = [
        ("Plantilla", template.name),
        ("Proyecto" if one else "Proyectos", names),
        ("Novedades de", plural(days, "día", "días")),
        ("Para", args.audience or template.audience),
    ]
    body = ReportIn(
        template=template.key,
        project_ids=[p.id for p in projects],
        title=title,
        audience=args.audience or template.audience,
        days=days,
    )
    label = f"Crear el informe «{title}»"
    box.proposals.append(
        Proposal(
            id=f"p{len(box.proposals) + 1}",
            project_id=one.id if one else None,
            project=one.name if one else "Cartera",
            title=label,
            details=[(name, value) for name, value in details if value],
            item=CreateReport(kind="create_report", body=body),
        )
    )
    place = Place(f"{one.code} · Propuesta", f"/projects/{one.id}", kind="engine") if one else None
    return ToolOutput(
        [
            box.say(
                f"{label}, con la plantilla «{template.name}». Confírmalo para crearlo: después "
                "podrás editarlo y descargarlo.",
                place or PORTFOLIO,
                RECOMMENDATION,
                value=details,
            )
        ]
    )


class RoutineArgs(ToolArgs):
    trigger: Trigger = Field(description="Cuándo: por calendario o al cumplirse algo.")
    action: Action = Field(description="Qué se hace entonces.")
    project: str | None = Field(
        default=None,
        description="Código de proyecto. Vacío = el que está abierto o, si no hay, todos. "
        "'*' = todos.",
    )
    name: RoutineName | None = Field(default=None, description="Vacío = se pone uno solo.")


@tool(
    "propose_routine",
    "Preparando una rutina",
    """Prepara una rutina para que quien pregunta la confirme: algo que la aplicación hará sola
    cada cierto tiempo (cada lunes, cada mes) o cuando se cumpla una condición (una tarea
    bloqueada varios días, algo que vence, un KPI que cruza un valor, un proyecto en riesgo).
    Puede avisar, crear un informe o añadir una tarea. Úsala cuando pidan que algo se repita o
    que se les avise en el futuro.""",
    RoutineArgs,
)
async def propose_routine(box: Toolbox, args: RoutineArgs) -> ToolOutput:
    if len(box.proposals) >= MAX_PROPOSALS:
        raise ToolInputError("Son demasiadas propuestas para una sola respuesta.")
    chosen = _chosen(box, [args.project] if args.project else [])
    project = chosen[0] if chosen else None
    try:
        body = RoutineIn(
            name=args.name,
            project_id=project.id if project else None,
            trigger=args.trigger,
            action=args.action,
        )
    except ValidationError as error:
        raise ToolInputError(str(error.errors()[0]["ctx"]["error"])) from error
    async with box.context.db.sessions() as db:
        try:
            await check_routine(db, box.principal, body)
        except AppError as error:
            raise ToolInputError(error.message) from error
        kpis = await workspace_kpis(db, box.principal.tenant.id)
    currency = project.currency if project else box.settings.currency
    templates = {t.key: t.name for t in report_templates().values()}
    when = describe_trigger(body.trigger, kpis, currency)
    then = describe_action(body.action, templates)
    name = body.name or default_name(body.trigger, body.action, kpis)
    details = [
        ("Cuándo", when),
        ("Qué hace", f"{then[0].upper()}{then[1:]}"),
        ("Proyecto", project.name if project else f"Todos ({len(box.projects)})"),
    ]
    label = f"Crear la rutina «{name}»"
    box.proposals.append(
        Proposal(
            id=f"p{len(box.proposals) + 1}",
            project_id=project.id if project else None,
            project=project.name if project else "Cartera",
            title=label,
            details=details,
            # Entera, con los valores por defecto: es lo que se guarda y se vuelve a leer.
            item=CreateRoutine(body=RoutineIn.model_validate(body.model_dump())),
        )
    )
    place = Place("Rutinas", "/routines", kind="engine")
    return ToolOutput(
        [
            box.say(
                f"{when}, {then}. Confírmalo para activarla: podrás pausarla cuando quieras.",
                place,
                RECOMMENDATION,
                value=details,
            )
        ]
    )
