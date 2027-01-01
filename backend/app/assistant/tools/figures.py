"""Cifras: KPIs, tendencias, finanzas y carga del equipo."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import Field

from app import formatting as fmt
from app.assistant.toolbox import (
    MAX_ROWS,
    PORTFOLIO,
    Finding,
    Place,
    ProjectArgs,
    ScopeArgs,
    Toolbox,
    ToolInputError,
    ToolOutput,
    tool,
)
from app.assistant.tools.status import (
    FACT,
    INFERENCE,
    PREDICTION,
    RECOMMENDATION,
    workload_for,
)
from app.intelligence.grading import plural
from app.intelligence.kpi.catalog import Kpi, KpiValue, build_kpi, builtin_kpis, kpi_value
from app.intelligence.kpi.evm import EvmResult
from app.intelligence.kpi.metrics import metric_catalog
from app.intelligence.rag.search import normalize
from app.intelligence.schedule.workload import OVERLOAD_PCT
from app.labels import HEALTH
from app.models import Project
from app.schemas.domain import HealthStatus
from app.services.kpis import Figures, current_metrics, has_mixed_currency, workspace_kpis

_WORST = (HealthStatus.RED, HealthStatus.ORANGE, HealthStatus.YELLOW, HealthStatus.GREEN)
NO_CATEGORY = "Sin categoría"
_NAMELESS = "partidas sin categoría"


async def _catalog(box: Toolbox) -> dict[str, Kpi]:
    async with box.context.db.sessions() as db:
        return await workspace_kpis(db, box.principal.tenant.id)


async def _figures(box: Toolbox, projects: tuple[Project, ...]) -> Figures:
    async with box.context.db.sessions() as db:
        return await current_metrics(box.context, db, box.principal.tenant, projects)


def _place(projects: tuple[Project, ...], label: str) -> Place:
    if len(projects) != 1:
        return Place(f"Cartera · {label}", "/kpis", kind="engine")
    [project] = projects
    return Place(f"{project.code} · {label}", f"/projects/{project.id}", kind="engine")


def _currency(projects: tuple[Project, ...]) -> str:
    return projects[0].currency if projects else "EUR"


def find_kpi(catalog: Mapping[str, Kpi], reference: str) -> Kpi | None:
    """Un KPI o una métrica base, por su clave o por su nombre."""
    wanted = normalize(reference).strip()
    if reference in catalog:
        return catalog[reference]
    metrics = metric_catalog()
    if reference in metrics:
        metric = metrics[reference]
        return build_kpi(
            {
                "key": metric.key,
                "name": metric.label,
                "formula": metric.key,
                "unit": metric.unit,
            }
        )
    exact = [k for k in catalog.values() if normalize(k.name) == wanted]
    partial = [k for k in catalog.values() if wanted and wanted in normalize(k.name)]
    for matches in (exact, partial):
        if matches:
            return matches[0]
    metric_match = next((m for m in metrics.values() if normalize(m.label) == wanted), None)
    return find_kpi(catalog, metric_match.key) if metric_match else None


def _describe(result: KpiValue, currency: str) -> str:
    kpi = result.kpi
    parts = []
    if result.status is not None and result.status is not HealthStatus.UNKNOWN:
        parts.append(HEALTH[result.status].lower())
    if kpi.target is not None:
        parts.append(f"objetivo {fmt.quantity(kpi.target, kpi.unit, currency)}")
    if result.delta is not None and abs(result.delta) > 1e-6:
        change = fmt.change(result.delta, kpi.unit, currency)
        if any(c in "123456789" for c in change):
            parts.append(f"{change} respecto a la semana pasada")
    detail = f" ({'; '.join(parts)})" if parts else ""
    return f"{kpi.name}: {fmt.quantity(result.value, kpi.unit, currency)}{detail}."


class KpisArgs(ScopeArgs):
    names: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="Claves o nombres de los KPIs. Vacío = todos, con los peores delante.",
    )


@tool(
    "get_kpis",
    "Calculando los KPIs",
    """Valor de los KPIs con su objetivo, su semáforo y el cambio respecto a la semana
    anterior, de un proyecto o de la cartera. Incluye los que ha definido el equipo.""",
    KpisArgs,
)
async def get_kpis(box: Toolbox, args: KpisArgs) -> ToolOutput:
    projects = box.some(args.project)
    catalog = await _catalog(box)
    wanted = [(name, find_kpi(catalog, name)) for name in args.names]
    unknown = [name for name, kpi in wanted if kpi is None]
    if unknown:
        names = ", ".join(f"{k.key} ({k.name})" for k in catalog.values())
        raise ToolInputError(f"No existe el KPI «{unknown[0]}». Disponibles: {names}.")
    figures = await _figures(box, projects)
    chosen = [kpi for _, kpi in wanted if kpi is not None] or list(catalog.values())
    results = [kpi_value(k, figures.now, figures.past, figures.same) for k in chosen]
    if not args.names:
        rank = {status: i for i, status in enumerate(_WORST)}
        results = sorted(results, key=lambda r: rank.get(r.status or HealthStatus.UNKNOWN, 9))
    currency, place = _currency(projects), _place(projects, "KPIs")
    rows = [
        {
            "key": r.kpi.key,
            "name": r.kpi.name,
            "value": round(r.value, 3) if r.value is not None else None,
            "unit": r.kpi.unit,
            "status": HEALTH[r.status] if r.status else None,
            "target": r.kpi.target,
            # Solo de los proyectos que ya estaban: no es el valor menos el de la semana.
            "change_in_a_week": round(r.delta, 3) if r.delta is not None else None,
            "formula": r.kpi.formula.source,
        }
        for r in results
    ]
    known = [r for r in results if r.value is not None]
    where = box.subject(projects)
    if args.names:
        lead = _describe(results[0], currency)
        out = box.listing(lead, place, rows, results[0].kpi.claim)
        rest = results[1:]
    else:
        bad = sum(1 for r in known if r.status in _WORST[:2])
        lead = f"De {plural(len(known), 'KPI', 'KPIs')} con datos {where}, " + (
            f"{plural(bad, 'está', 'están')} en riesgo o en estado crítico."
            if bad
            else "ninguno está en riesgo."
        )
        out = box.listing(lead, place, rows)
        rest = [r for r in known if r.status in _WORST[:3]][:8] or known[:6]
    out.findings += [box.say(_describe(r, currency), place, r.kpi.claim) for r in rest]
    if not args.names and has_mixed_currency(projects):
        out.findings.append(
            box.say("Los importes no se suman: hay proyectos en monedas distintas.", place)
        )
    return out


class TrendArgs(ScopeArgs):
    metric: str = Field(description="Clave o nombre de un KPI o de una métrica base.")
    weeks: int = Field(default=12, ge=2, le=52, description="Semanas hacia atrás.")


@tool(
    "get_metric_trend",
    "Siguiendo la evolución",
    """Evolución semanal de un KPI o de una métrica: de dónde venía, dónde está, y su
    máximo y su mínimo en el periodo.""",
    TrendArgs,
)
async def get_metric_trend(box: Toolbox, args: TrendArgs) -> ToolOutput:
    projects = box.some(args.project)
    kpi = find_kpi(await _catalog(box), args.metric)
    if kpi is None:
        names = ", ".join(sorted(metric_catalog()))
        raise ToolInputError(f"No existe «{args.metric}». Métricas: {names}.")
    figures = await _figures(box, projects)
    result = kpi_value(kpi, figures.now, figures.past[-args.weeks :])
    series = [(week, value) for week, value in result.series if value is not None]
    currency = _currency(projects)
    place = _place(projects, kpi.name)
    where = box.subject(projects)
    rows = [{"week": week, "value": round(value, 3)} for week, value in series]
    if len(series) < 2:
        return box.listing(
            f"No hay histórico suficiente de «{kpi.name}» {where} para ver una tendencia.",
            place,
            rows,
        )
    first, last = series[0][1], series[-1][1]
    before, now = (fmt.quantity(v, kpi.unit, currency) for v in (first, last))
    weeks = plural(len(series) - 1, "semana", "semanas")
    if before == now:
        lead = f"{kpi.name} {where} está igual que hace {weeks}: {now}."
    else:
        verb = "ha subido" if last > first else "ha bajado"
        lead = f"{kpi.name} {where} {verb} {fmt.of(before)} {fmt.to(now)} en {weeks}."
    out = box.listing(lead, place, rows, kpi.claim)
    values = [v for _, v in series]
    top, low = max(values), min(values)
    if top != low:
        extremes = (
            f"En ese tiempo ha estado entre {fmt.quantity(low, kpi.unit, currency)} "
            f"y {fmt.quantity(top, kpi.unit, currency)}."
        )
        out.findings.append(box.say(extremes, place, kpi.claim))
    skipped = next(i for i, (_, v) in enumerate(result.series) if v is not None)
    then = [*figures.counts[-args.weeks :], len(projects)][skipped] if len(projects) > 1 else 1
    if then != len(projects):
        # Con otros proyectos dentro, el cambio no dice que nada vaya mejor ni peor.
        started = plural(then, "proyecto", "proyectos")
        out.findings.append(
            box.say(f"Al principio contaba {started} y ahora {len(projects)}.", place)
        )
    elif result.is_improving is not None and kpi.thresholds:
        better = last > first if kpi.direction == "up" else last < first
        if before != now:
            out.findings.append(
                box.say(f"Es un cambio a {'mejor' if better else 'peor'}.", place, INFERENCE)
            )
    return out


def _overspent(by_category: Mapping[str, list[float]], currency: str) -> str | None:
    """Las categorías que ya han gastado más de lo que tenían."""
    over = sorted(
        ((actual - planned, name) for name, (planned, actual) in by_category.items()), reverse=True
    )
    names = [
        f"{_NAMELESS if name == NO_CATEGORY else name} (+{fmt.money(amount, currency)})"
        for amount, name in over[:3]
        if amount >= 1
    ]
    return f"Ya se ha gastado más de lo presupuestado en {fmt.join(names)}." if names else None


def _what_is_left(box: Toolbox, evm: EvmResult, currency: str, place: Place) -> list[Finding]:
    """Si con el dinero que queda se puede acabar lo que falta, y qué hacer si no."""
    money, work = evm.bac - evm.ac, evm.bac - evm.ev
    if work < evm.bac * 0.005:
        return []
    value = fmt.money(work, currency)
    if money <= 0:
        text = f"El presupuesto está agotado y falta trabajo valorado en {value}."
        status: HealthStatus | None = HealthStatus.RED
    else:
        needed = work / money
        # El mismo semáforo que el KPI: lo que allí sale en rojo aquí pide una decisión.
        status = builtin_kpis()["tcpi"].status(needed)
        text = (
            f"Quedan {fmt.money(money, currency)} para un trabajo valorado en {value}: para acabar "
            f"dentro del presupuesto habría que rendir {fmt.number(needed, 2)} veces lo previsto."
        )
    if status in (None, HealthStatus.UNKNOWN, HealthStatus.GREEN):
        return []
    action = (
        "Pedir una ampliación del presupuesto o recortar alcance: con lo que queda no llega."
        if status is HealthStatus.RED
        else "Revisar las partidas que más se desvían mientras todavía hay margen."
    )
    return [box.say(text, place, INFERENCE), box.say(action, place, RECOMMENDATION)]


@tool(
    "get_finance",
    "Revisando el presupuesto",
    """Presupuesto, gasto y valor ganado de un proyecto: índices de coste y plazo (CPI y
    SPI) y proyección del coste final.""",
    ProjectArgs,
)
async def get_finance(box: Toolbox, args: ProjectArgs) -> ToolOutput:
    item = await box.load_one(args.project)
    evm = item.analysis.evm
    place = item.at("budget")
    if evm is None or not evm.has_estimates:
        text = f"{item.name} no tiene presupuesto ni horas estimadas que valorar."
        return box.listing(text, place, {})
    if evm.unit == "hours":
        out = box.listing(
            f"{item.name} no tiene presupuesto en dinero, así que se mide en horas: "
            f"{fmt.quantity(evm.ac, 'hours')} dedicadas de {fmt.quantity(evm.bac, 'hours')} "
            "previstas.",
            place,
            {
                "unit": "hours",
                "bac": evm.bac,
                "pv": evm.pv,
                "ev": evm.ev,
                "ac": evm.ac,
                "tasks_without_hours": evm.tasks_without_hours,
            },
        )
    else:
        by_category: dict[str, list[float]] = {}
        for row in item.analysis.data.budget:
            bucket = by_category.setdefault(row.category or NO_CATEGORY, [0.0, 0.0])
            bucket[0] += row.planned_amount or 0
            bucket[1] += row.actual_amount or 0
        data = {
            "currency": item.currency,
            "bac": round(evm.bac),
            "pv": None if evm.pv is None else round(evm.pv),
            "ev": round(evm.ev),
            "ac": round(evm.ac),
            "spi": evm.spi,
            "cpi": evm.cpi,
            "eac": evm.eac,
            "eac_variance_pct": evm.eac_variance_pct,
            "progress_is_declared": evm.progress_is_declared,
            "by_category": {
                name: {"planned": round(planned), "actual": round(actual)}
                for name, (planned, actual) in by_category.items()
            },
        }
        share = 100 * evm.ac / evm.bac if evm.bac else 0.0
        done = 100 * evm.ev / evm.bac if evm.bac else 0.0
        out = box.listing(
            f"{item.name} ha gastado {fmt.money(evm.ac, item.currency)} de "
            f"{fmt.money(evm.bac, item.currency)} ({fmt.quantity(share, 'pct')}) y lleva hecho "
            f"el {fmt.quantity(done, 'pct')} del trabajo.",
            place,
            data,
        )
        if overspent := _overspent(by_category, item.currency):
            out.findings.append(box.say(overspent, place))
    if evm.cpi is not None:
        meaning = (
            "cuesta más de lo previsto"
            if evm.cpi < 0.995
            else "cuesta menos de lo previsto"
            if evm.cpi > 1.005
            else "cuesta lo previsto"
        )
        out.findings.append(
            box.say(f"CPI de {fmt.number(evm.cpi, 2)}: el trabajo hecho {meaning}.", place)
        )
    if evm.spi is not None:
        meaning = (
            "se avanza más despacio de lo planificado"
            if evm.spi < 0.995
            else "se avanza más deprisa de lo planificado"
            if evm.spi > 1.005
            else "se avanza al ritmo planificado"
        )
        out.findings.append(
            box.say(f"SPI de {fmt.number(evm.spi, 2)}: {meaning}.", item.at("project_plan"))
        )
    variance = evm.eac_variance_pct
    if evm.eac is not None and variance is not None and evm.unit == "currency":
        side = "por encima" if variance > 0 else "por debajo"
        caution = "" if evm.progress_is_declared else " El avance de alguna tarea es estimado."
        out.findings.append(
            box.say(
                f"Si sigue así acabará costando {fmt.money(evm.eac, item.currency)}, un "
                f"{fmt.quantity(abs(variance), 'pct')} {side} del presupuesto.{caution}",
                place,
                PREDICTION,
            )
        )
    if evm.unit == "currency":
        out.findings += _what_is_left(box, evm, item.currency, place)
    return out


class TeamArgs(ScopeArgs):
    person: str | None = Field(default=None, description="Nombre, o parte, de la persona.")
    weeks: int = Field(default=8, ge=1, le=26, description="Semanas hacia delante.")


@tool(
    "get_team_load",
    "Mirando la carga del equipo",
    """Carga semanal de cada persona frente a su disponibilidad, con sus ausencias y el
    trabajo que le queda.""",
    TeamArgs,
)
async def get_team_load(box: Toolbox, args: TeamArgs) -> ToolOutput:
    projects = box.some(args.project)
    scoped = await box.load(projects)
    people = [
        (item, person)
        for item in scoped
        for person in workload_for(box, item, args.weeks)
        if not args.person or normalize(args.person) in normalize(person.name)
    ]
    where = box.subject(projects)
    place = scoped[0].at("resources") if len(scoped) == 1 else PORTFOLIO
    if not people:
        who = f"«{args.person}» no aparece" if args.person else "No hay nadie en el equipo"
        return box.listing(f"{who} {where}.", place, [])
    people.sort(key=lambda pair: -(pair[1].peak_pct or 0))
    rows = [
        {
            "project": item.project.code,
            "name": person.name,
            "role": person.role,
            "open_tasks": person.open_tasks,
            "remaining_hours": person.remaining_hours,
            "peak_load_pct": person.peak_pct,
            "weeks": [
                {"week": w.start, "load_pct": w.load_pct, "hours": w.hours} for w in person.weeks
            ],
            "absences": person.absences,
        }
        for item, person in people[:MAX_ROWS]
    ]
    over = [(i, p) for i, p in people if p.overloaded_weeks]
    limit = fmt.quantity(OVERLOAD_PCT, "pct")
    if args.person and len({p.name for _, p in people}) == 1:
        [name] = {p.name for _, p in people}
        total = sum(p.open_tasks for _, p in people)
        hours = sum(p.remaining_hours for _, p in people)
        lead = (
            f"{name} lleva {plural(total, 'tarea abierta', 'tareas abiertas')} {where}, con "
            f"{fmt.quantity(hours, 'hours')} de trabajo pendiente."
        )
    elif over:
        lead = (
            f"{plural(len(over), 'persona pasa', 'personas pasan')} del {limit} de su tiempo en "
            f"alguna de las próximas {plural(args.weeks, 'semana', 'semanas')} {where}."
        )
    else:
        lead = f"Nadie pasa del {limit} de su tiempo {where} en las próximas semanas."
    out = box.listing(lead, place, rows)
    stretched = [(i, p) for i, p in people if (p.allocation_pct or 0) > 100]
    if stretched:
        busy = [
            f"{p.name} ({fmt.quantity(p.allocation_pct, 'pct')}"
            f"{f' en {i.name}' if len(scoped) > 1 else ''})"
            for i, p in stretched[:4]
        ]
        out.findings += [
            box.say(f"Con más de una jornada asignada: {fmt.join(busy)}.", place),
            box.say("Repartir parte de su trabajo o ajustar su dedicación.", place, RECOMMENDATION),
        ]
    shown = people if args.person else (over or people)
    for item, person in shown[:6]:
        prefix = f"{item.name} · " if len(scoped) > 1 else ""
        peak = max(person.weeks, key=lambda w: w.load_pct or 0, default=None)
        load = (
            f"llega al {fmt.quantity(round(peak.load_pct), 'pct')} de carga en la semana del "
            f"{fmt.short_date(peak.start)}"
            if peak is not None and peak.load_pct
            else "sin carga prevista"
        )
        text = (
            f"{prefix}{person.name}: {load}, con "
            f"{plural(person.open_tasks, 'tarea abierta', 'tareas abiertas')}."
        )
        out.findings.append(box.say(text, item.at("resources", person.name)))
    away = [
        (item, person, start, end)
        for item, person in people
        for start, end in person.absences
        if end >= box.today
    ]
    away.sort(key=lambda row: row[2])
    if away:
        names = fmt.join(
            [f"{p.name} del {fmt.day_month(a)} al {fmt.day_month(b)}" for _, p, a, b in away[:4]]
        )
        out.findings.append(box.say(f"Ausencias previstas: {names}.", place, FACT))
    return out
