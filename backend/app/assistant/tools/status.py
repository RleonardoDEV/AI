"""Cómo va: cartera, estado de un proyecto, prioridades, avisos y novedades."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import select

from app import formatting as fmt
from app.assistant.toolbox import (
    MAX_ROWS,
    PORTFOLIO,
    Finding,
    Place,
    ProjectArgs,
    ScopeArgs,
    Scoped,
    ToolArgs,
    Toolbox,
    ToolOutput,
    tool,
)
from app.intelligence.attention import AttentionItem, attention_items
from app.intelligence.changes import RecentChanges, recent_changes
from app.intelligence.grading import plural
from app.intelligence.kpi.catalog import builtin_kpis
from app.intelligence.kpi.formula import evaluate
from app.intelligence.rag.search import normalize
from app.intelligence.schedule.workload import PersonLoad, compute_workload
from app.labels import DIMENSION, HEALTH, REGISTER_KIND
from app.models import Alert, AlertStatus
from app.schemas.domain import ClaimType, HealthStatus, RegisterRow

FACT, PREDICTION = ClaimType.FACT, ClaimType.PREDICTION
INFERENCE, RECOMMENDATION = ClaimType.INFERENCE, ClaimType.RECOMMENDATION

_SEVERITY = (
    HealthStatus.RED,
    HealthStatus.ORANGE,
    HealthStatus.YELLOW,
    HealthStatus.UNKNOWN,
    HealthStatus.GREEN,
)
# Cómo se dice el estado dentro de una frase.
STATE = {
    HealthStatus.GREEN: "en buen estado",
    HealthStatus.YELLOW: "a vigilar",
    HealthStatus.ORANGE: "en riesgo",
    HealthStatus.RED: "en estado crítico",
    HealthStatus.UNKNOWN: "sin datos suficientes para valorarlo",
}


def _progress(item: Scoped) -> float | None:
    return evaluate(builtin_kpis()["progress"].formula, item.analysis.metrics)


@tool(
    "get_portfolio",
    "Revisando la cartera",
    """Estado de todos los proyectos a los que tiene acceso la persona: salud, avance,
    probabilidad de retraso y fechas. Úsala para comparar proyectos o cuando no se
    pregunta por uno concreto.""",
    ToolArgs,
)
async def get_portfolio(box: Toolbox, _args: ToolArgs) -> ToolOutput:
    if not box.projects:
        return box.listing("Todavía no hay ningún proyecto.", PORTFOLIO, [])
    items = await box.load(box.projects)
    items.sort(key=lambda i: (_SEVERITY.index(i.analysis.health.overall), i.project.code))
    counts = Counter(i.analysis.health.overall for i in items)
    rows = []
    for item in items:
        forecast, metrics = item.analysis.forecast, item.analysis.metrics
        progress = _progress(item)
        rows.append(
            {
                "project": item.project.code,
                "name": item.name,
                "health": HEALTH[item.analysis.health.overall],
                "progress_pct": round(progress, 1) if progress is not None else None,
                "delay_probability_pct": forecast.delay_probability if forecast else None,
                "committed_finish": item.analysis.schedule.committed_finish,
                "projected_finish": item.analysis.schedule.projected_finish,
                "tasks_overdue": metrics.get("tasks_overdue"),
                "tasks_blocked": metrics.get("tasks_blocked"),
                "risks_high": metrics.get("risks_high"),
            }
        )
    states = fmt.join([f"{counts[s]} {STATE[s]}" for s in _SEVERITY if counts[s]])
    out = box.listing(
        f"Hay {plural(len(items), 'proyecto', 'proyectos')}: {states}.", PORTFOLIO, rows
    )
    for item in [i for i in items if i.analysis.health.overall is not HealthStatus.GREEN][:6]:
        metrics = item.analysis.metrics
        worst = [
            DIMENSION[d.dimension].lower()
            for d in item.analysis.health.dimensions
            if d.status is item.analysis.health.overall and d.is_known
        ]
        progress = _progress(item)
        parts = [f"avance del {fmt.quantity(progress, 'pct')}"] if progress is not None else []
        if count := int(metrics.get("tasks_blocked") or 0):
            parts.append(plural(count, "tarea bloqueada", "tareas bloqueadas"))
        if count := int(metrics.get("tasks_overdue") or 0):
            parts.append(plural(count, "tarea vencida", "tareas vencidas"))
        reason = f" por {fmt.join(worst[:3])}" if worst else ""
        out.findings.append(
            box.say(
                f"{item.name} está {STATE[item.analysis.health.overall]}{reason}: "
                f"{fmt.join(parts) or 'sin avance registrado'}.",
                item.view("Estado"),
            )
        )
    late = [
        (i.analysis.forecast.delay_probability, i)
        for i in items
        if i.analysis.forecast is not None and i.analysis.forecast.delay_probability >= 50
    ]
    if late:
        late.sort(key=lambda pair: -pair[0])
        names = fmt.join([f"{i.name} ({fmt.chance(p)})" for p, i in late[:4]])
        out.findings.append(
            box.say(f"Con más probabilidad de retrasarse: {names}.", PORTFOLIO, PREDICTION)
        )
    return out


@tool(
    "get_project_health",
    "Comprobando el estado",
    """Estado de un proyecto en siete dimensiones (plazo, presupuesto, equipo, alcance,
    calidad, dependencias y cliente), con el motivo de cada una. Lo calculan reglas
    fijas, no un modelo.""",
    ProjectArgs,
)
async def get_project_health(box: Toolbox, args: ProjectArgs) -> ToolOutput:
    item = await box.load_one(args.project)
    health = item.analysis.health
    place = item.view(f"Estado (reglas v{health.rules_version})")
    causes = [
        DIMENSION[d.dimension].lower()
        for d in health.dimensions
        if d.is_known and d.status is health.overall
    ]
    reason = (
        f". Lo determina{'n' if len(causes) > 1 else ''}: {fmt.join(causes)}"
        if causes and health.overall is not HealthStatus.GREEN
        else ""
    )
    data = {DIMENSION[d.dimension]: HEALTH[d.status] for d in health.dimensions}
    out = box.listing(f"{item.name} está {STATE[health.overall]}{reason}.", place, data)
    for dimension in sorted(health.dimensions, key=lambda d: _SEVERITY.index(d.status)):
        if not dimension.is_known or dimension.status is HealthStatus.GREEN:
            continue
        for motive in dimension.reasons[:2]:
            text = motive.text.rstrip(".")
            evidence = box.ledger.adopt(
                motive.evidence,
                summary=text,
                locator=f"{item.project.code} · {motive.evidence.locator or 'Estado'}",
                document_path=place.link,
            )
            out.findings.append(
                Finding(
                    f"{DIMENSION[dimension.dimension]}: {text[:1].lower()}{text[1:]}.",
                    evidence.claim_type,
                    (evidence.evidence_id,),
                )
            )
    good = [DIMENSION[d.dimension].lower() for d in health.dimensions if d.status.value == "GREEN"]
    if good:
        out.findings.append(box.say(f"Sin problemas en {fmt.join(good)}.", place))
    unknown = [DIMENSION[d.dimension].lower() for d in health.dimensions if not d.is_known]
    if unknown:
        out.findings.append(box.say(f"Faltan datos para valorar {fmt.join(unknown)}.", place))
    return out


def workload_for(box: Toolbox, item: Scoped, weeks: int = 10) -> tuple[PersonLoad, ...]:
    analysis = item.analysis
    return compute_workload(
        analysis.data,
        analysis.network,
        analysis.schedule,
        calendar=box.settings.calendar(),
        weeks=weeks,
    )


_SOURCES = {
    "task": "project_plan",
    "risk": "risks",
    "register": "register",
    "person": "resources",
}


AttentionKind = Literal["task", "blocked", "milestone", "risk", "issue", "decision", "person"]
# Qué asuntos entran en cada tipo por el que se puede preguntar.
_ABOUT: dict[str, frozenset[str]] = {
    "task": frozenset(
        {"blocked", "overdue", "milestone_overdue", "milestone_at_risk", "unassigned"}
    ),
    "blocked": frozenset({"blocked"}),
    "milestone": frozenset({"milestone_overdue", "milestone_at_risk"}),
    "risk": frozenset({"unmitigated_risk"}),
    "issue": frozenset({"high_issue"}),
    "decision": frozenset({"decision_overdue"}),
    "person": frozenset({"overload"}),
}


class AttentionArgs(ScopeArgs):
    kind: AttentionKind | None = Field(
        default=None,
        description="Solo de un tipo: task = tareas e hitos, blocked = tareas bloqueadas, "
        "milestone = hitos, risk = riesgos, issue = incidencias, decision = decisiones "
        "pendientes, person = sobrecargas. Vacío = todo.",
    )


@tool(
    "get_attention",
    "Buscando lo más urgente",
    """Qué merece atención ahora, por orden de urgencia, con el siguiente paso sugerido:
    bloqueos, vencimientos, decisiones pendientes, riesgos sin plan y sobrecargas.""",
    AttentionArgs,
)
async def get_attention(box: Toolbox, args: AttentionArgs) -> ToolOutput:
    projects = box.some(args.project)
    scoped = await box.load(projects)
    order = {"critical": 0, "warning": 1, "info": 2}
    found: list[tuple[Scoped, AttentionItem]] = [
        (item, attention)
        for item in scoped
        for attention in attention_items(item.analysis, workload_for(box, item))
        if args.kind is None or attention.kind in _ABOUT[args.kind]
    ]
    found.sort(key=lambda pair: (order[pair[1].urgency], -pair[1].weight))
    urgent = sum(1 for _, a in found if a.urgency == "critical")
    where = box.subject(projects)
    place = scoped[0].view("Prioridades") if len(scoped) == 1 else PORTFOLIO
    if not found:
        return box.listing(f"No hay nada urgente {where}.", place, [])
    rows = [
        {
            "project": item.project.code,
            "urgency": a.urgency,
            "title": a.title,
            "detail": a.detail,
            "suggested_action": a.action,
            "owner": a.owner,
            "key": a.ref_key,
        }
        for item, a in found[:MAX_ROWS]
    ]
    lead = (
        f"{plural(urgent, 'asunto urgente', 'asuntos urgentes')} {where}"
        if urgent
        else f"Nada crítico {where}"
    )
    others = len(found) - urgent
    lead += f" y {plural(others, 'aviso', 'avisos')} más." if others else "."
    out = box.listing(lead, place, rows)
    for position, (item, a) in enumerate(found[:6]):
        prefix = f"{item.name} · " if len(scoped) > 1 else ""
        at = item.at(_SOURCES[a.ref_type], a.ref_key)
        detail = a.detail.rstrip(".")
        text = f"{prefix}{a.title}: {detail[:1].lower()}{detail[1:]}."
        claim = PREDICTION if a.kind == "milestone_at_risk" else FACT
        out.findings.append(box.say(text, at, claim))
        if position < 3:
            who = f" ({a.owner})" if a.owner and a.ref_type != "person" else ""
            out.findings.append(box.say(f"{a.action}{who}.", at, RECOMMENDATION))
    return out


class WarningsArgs(ScopeArgs):
    alert: str | None = Field(
        default=None, max_length=200, description="Título de una alerta, para ver solo esa."
    )


@tool(
    "list_early_warnings",
    "Consultando las alertas",
    """Alertas de tendencia abiertas: indicadores que llevan semanas empeorando aunque
    todavía no hayan cruzado su umbral.""",
    WarningsArgs,
)
async def list_early_warnings(box: Toolbox, args: WarningsArgs) -> ToolOutput:
    projects = {p.id: p for p in box.some(args.project)}
    async with box.context.db.sessions() as db:
        alerts = (
            await db.scalars(
                select(Alert)
                .where(Alert.project_id.in_(projects), Alert.status != AlertStatus.RESOLVED)
                .order_by(Alert.created_at.desc())
            )
        ).all()
    rank = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    ordered = sorted(alerts, key=lambda a: rank[a.severity])
    where = box.subject(tuple(projects.values()))
    only = next(iter(projects.values())) if len(projects) == 1 else None
    link = Place(f"{only.code} · Alertas" if only else "Alertas", "/alerts")
    if args.alert:
        ordered = [a for a in ordered if normalize(args.alert) in normalize(a.title)]
        if not ordered:
            text = f"La alerta «{args.alert}» ya no está abierta {where}."
            return box.listing(text, link, [])
    if not ordered:
        return box.listing(f"No hay alertas de tendencia abiertas {where}.", link, [])
    rows = [
        {
            "project": projects[a.project_id].code,
            "severity": a.severity,
            "title": a.title,
            "message": a.message,
            "since": a.created_at.date(),
            "acknowledged": a.status == AlertStatus.ACKNOWLEDGED,
        }
        for a in ordered[:MAX_ROWS]
    ]
    total = plural(len(ordered), "alerta de tendencia abierta", "alertas de tendencia abiertas")
    lead = f"Hay {total} {where}."
    if args.alert:
        since = f"«{ordered[0].title}» está abierta"
        lead = (
            f"{since} {where} desde el {fmt.short_date(ordered[0].created_at.date())}."
            if len(ordered) == 1
            else f"{since} en {plural(len(ordered), 'proyecto', 'proyectos')}."
        )
    out = box.listing(lead, link, rows)
    for alert in ordered[:8]:
        project = projects[alert.project_id]
        prefix = f"{project.name}: " if len(projects) > 1 else ""
        out.findings.append(
            box.say(
                f"{prefix}{alert.message}",
                Place(f"{project.code} · Alertas", f"/alerts?project={project.id}", kind="engine"),
            )
        )
    return out


class ChangesArgs(ScopeArgs):
    days: int = Field(default=7, ge=1, le=60, description="Días hacia atrás.")


def _changes_data(changes: RecentChanges) -> dict[str, Any]:
    return {
        "since": changes.since,
        "finished": [{"key": t.task_id, "title": t.task} for t in changes.finished],
        "blocked": [
            {"key": t.task_id, "title": t.task, "reason": t.blocked_reason} for t in changes.blocked
        ],
        "newly_overdue": [{"key": t.task_id, "title": t.task} for t in changes.overdue],
        "new_risks": [{"key": r.risk_id, "text": r.description} for r in changes.new_risks],
        "opened": [{"key": i.item_id, "title": i.title} for i in changes.opened],
        "closed": [{"key": i.item_id, "title": i.title} for i in changes.closed],
    }


def _quoted(names: list[str], limit: int = 4) -> str:
    """«A», «B» y 3 más."""
    shown = [f"«{n}»" for n in names[:limit]]
    rest = len(names) - limit
    return fmt.join([*shown, f"{rest} más"] if rest > 0 else shown)


def _register_names(items: Sequence[RegisterRow]) -> str:
    return fmt.join([f"{REGISTER_KIND[i.kind].lower()} «{i.title}»" for i in items[:4]])


def _changes_line(changes: RecentChanges) -> str:
    """Una línea por proyecto: «2 tareas terminadas y 1 bloqueo nuevo»."""
    counts = (
        (len(changes.finished), "tarea terminada", "tareas terminadas"),
        (len(changes.blocked), "bloqueo nuevo", "bloqueos nuevos"),
        (len(changes.overdue), "tarea que ha vencido", "tareas que han vencido"),
        (len(changes.new_risks), "riesgo nuevo", "riesgos nuevos"),
        (len(changes.opened), "asunto abierto", "asuntos abiertos"),
        (len(changes.closed), "asunto cerrado", "asuntos cerrados"),
    )
    parts = [plural(n, one, many) for n, one, many in counts if n]
    text = fmt.join(parts)
    overall = next((c for c in changes.health if c.dimension is None), None)
    if overall:
        moved = f"pasa de «{HEALTH[overall.before]}» a «{HEALTH[overall.now]}»"
        text = f"{text}; {moved}" if text else moved
    return text


async def _portfolio_changes(box: Toolbox, scoped: list[Scoped], days: int) -> ToolOutput:
    history = await box.history([i.project for i in scoped])
    found = [(i, recent_changes(i.analysis, history[i.project.id], days)) for i in scoped]
    moved = [(i, c, text) for i, c in found if (text := _changes_line(c))]
    # Primero lo que ha cambiado de estado y lo que se ha torcido.
    moved.sort(
        key=lambda m: (
            not any(c.dimension is None for c in m[1].health),
            -len(m[1].blocked) - len(m[1].overdue),
            -len(m[1].finished),
        )
    )
    period = f"En los últimos {plural(days, 'día', 'días')}"
    data = [{"project": i.project.code, **_changes_data(c)} for i, c, _ in moved]
    where = box.subject([i.project for i in scoped])
    if not moved:
        return box.listing(f"{period} no consta ningún cambio {where}.", PORTFOLIO, data)
    done = sum(len(c.finished) for _, c, _ in moved)
    late = sum(len(c.overdue) for _, c, _ in moved)
    lead = f"{period} se {'ha' if done == 1 else 'han'} terminado {plural(done, 'tarea', 'tareas')}"
    if late:
        lead += f" y {'ha' if late == 1 else 'han'} vencido {late} sin terminar"
    lead += f" {where}"
    out = box.listing(f"{lead}.", PORTFOLIO, data)
    out.findings += [box.say(f"{i.name}: {text}.", i.view("Novedades")) for i, _, text in moved]
    return out


@tool(
    "get_recent_changes",
    "Repasando los últimos cambios",
    """Novedades de los últimos días en uno o en todos los proyectos: tareas terminadas,
    bloqueos nuevos, vencimientos, riesgos e incidencias, y cómo se han movido el estado y,
    con un solo proyecto, los KPIs.""",
    ChangesArgs,
)
async def get_recent_changes(box: Toolbox, args: ChangesArgs) -> ToolOutput:
    scoped = await box.load(box.some(args.project))
    if len(scoped) != 1:
        return await _portfolio_changes(box, scoped, args.days)
    [item] = scoped
    history = (await box.history([item.project]))[item.project.id]
    changes = recent_changes(item.analysis, history, args.days)
    plan, register = item.at("project_plan"), item.at("register")
    period = f"En los últimos {plural(args.days, 'día', 'días')}"
    data = _changes_data(changes)
    if changes.is_empty:
        return box.listing(f"{period} no consta ningún cambio en {item.name}.", plan, data)
    done = len(changes.finished)
    lead = (
        f"{period} se {'ha' if done == 1 else 'han'} terminado "
        f"{plural(done, 'tarea', 'tareas')} en {item.name}: "
        f"{_quoted([t.task for t in changes.finished])}"
        if done
        else f"{period} no se ha terminado ninguna tarea en {item.name}"
    )
    out = box.listing(f"{lead}.", plan, data)
    state = item.view("Estado")
    for change in changes.health:
        what = f"{DIMENSION[change.dimension]}" if change.dimension else "El estado general"
        out.findings.append(
            box.say(
                f"{what} ha pasado de «{HEALTH[change.before]}» a «{HEALTH[change.now]}».", state
            )
        )
    for kpi in changes.kpis[:4]:
        moved = "sube" if kpi.now > kpi.before else "baja"
        before, now = (fmt.quantity(v, kpi.kpi.unit, item.currency) for v in (kpi.before, kpi.now))
        if before != now:
            out.findings.append(
                box.say(
                    f"{kpi.kpi.name}: {moved} {fmt.of(before)} {fmt.to(now)}.", state, kpi.kpi.claim
                )
            )

    def count(items: Sequence[Any], one: str, many: str) -> str:
        return one if len(items) == 1 else many

    if changes.blocked:
        what = count(changes.blocked, "Se ha bloqueado", "Se han bloqueado")
        names = _quoted([t.task for t in changes.blocked])
        out.findings.append(box.say(f"{what} {names}.", plan))
    if changes.overdue:
        what = count(changes.overdue, "Ha vencido sin terminar", "Han vencido sin terminar")
        names = _quoted([t.task for t in changes.overdue])
        out.findings.append(box.say(f"{what} {names}.", plan))
    if changes.new_risks:
        what = count(changes.new_risks, "Riesgo nuevo", "Riesgos nuevos")
        names = _quoted([r.description for r in changes.new_risks], 3)
        out.findings.append(box.say(f"{what}: {names}.", item.at("risks")))
    if changes.opened:
        what = count(changes.opened, "Se ha abierto", "Se han abierto")
        out.findings.append(box.say(f"{what}: {_register_names(changes.opened)}.", register))
    if changes.closed:
        what = count(changes.closed, "Se ha cerrado", "Se han cerrado")
        out.findings.append(box.say(f"{what}: {_register_names(changes.closed)}.", register))
    return out
