"""Riesgos, incidencias, cambios y decisiones."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app import formatting as fmt
from app.assistant.toolbox import (
    MAX_ROWS,
    PORTFOLIO,
    ScopeArgs,
    Scoped,
    Toolbox,
    ToolOutput,
    tool,
)
from app.intelligence.grading import plural
from app.intelligence.rag.search import normalize
from app.labels import LEVEL, REGISTER_STATUS, RISK_STATUS
from app.schemas.domain import Level, RegisterKind, RegisterRow, RiskRow


class RisksArgs(ScopeArgs):
    only_high: bool = Field(default=False, description="Solo los de probabilidad e impacto altos.")
    without_plan: bool = Field(default=False, description="Solo los que no tienen mitigación.")
    include_closed: bool = Field(default=False, description="Incluir los ya cerrados.")
    owner: str | None = Field(default=None, description="Nombre, o parte, de la persona.")


_IMPACT = {Level.LOW: "bajo", Level.MEDIUM: "medio", Level.HIGH: "alto"}


def _level(value: Level | None) -> str:
    return LEVEL[value].lower() if value else "sin valorar"


def _risk_text(risk: RiskRow) -> str:
    plan = f"Mitigación: {risk.mitigation.rstrip('.')}." if risk.mitigation else "Sin mitigación."
    owner = f", {risk.owner}" if risk.owner else ""
    impact = _IMPACT[risk.impact] if risk.impact else "sin valorar"
    return (
        f"{risk.risk_id} · {risk.description.rstrip('.')}: "
        f"probabilidad {_level(risk.probability)}, impacto {impact}{owner}. {plan}"
    )


@tool(
    "list_risks",
    "Revisando los riesgos",
    """Riesgos registrados, de más a menos graves, con su probabilidad, impacto,
    responsable y plan de mitigación.""",
    RisksArgs,
)
async def list_risks(box: Toolbox, args: RisksArgs) -> ToolOutput:
    projects = box.some(args.project)
    scoped = await box.load(projects)
    found: list[tuple[Scoped, RiskRow]] = []
    for item in scoped:
        for risk in item.analysis.data.risks:
            if not risk.is_open and not args.include_closed:
                continue
            if args.only_high and risk.severity_score < 6:
                continue
            if args.without_plan and risk.mitigation:
                continue
            if args.owner and normalize(args.owner) not in normalize(risk.owner or ""):
                continue
            found.append((item, risk))
    found.sort(key=lambda pair: (not pair[1].is_open, -pair[1].severity_score, pair[1].risk_id))
    where = box.subject(projects)
    place = scoped[0].at("risks") if len(scoped) == 1 else PORTFOLIO
    kind = " altos" if args.only_high else ""
    kind += "" if args.include_closed else " abiertos"
    kind += " sin plan de mitigación" if args.without_plan else ""
    if not found:
        return box.listing(f"No constan riesgos{kind} {where}.", place, [])
    rows = [
        {
            "project": item.project.code,
            "key": risk.risk_id,
            "description": risk.description,
            "category": risk.category,
            "probability": _level(risk.probability),
            "impact": _level(risk.impact),
            "severity_1_to_9": risk.severity_score,
            "status": RISK_STATUS[risk.status],
            "owner": risk.owner,
            "mitigation": risk.mitigation,
            "due_date": risk.due_date,
        }
        for item, risk in found[:MAX_ROWS]
    ]
    single = kind.replace("altos", "alto").replace("abiertos", "abierto")
    lead = f"Hay {plural(len(found), f'riesgo{single}', f'riesgos{kind}')} {where}"
    high = sum(1 for _, r in found if r.severity_score >= 6)
    if high and not args.only_high:
        lead += f", {plural(high, 'alto', 'altos')}"
    out = box.listing(f"{lead}.", place, rows)
    for item, risk in found[:8]:
        prefix = f"{item.name} · " if len(scoped) > 1 else ""
        out.findings.append(box.say(f"{prefix}{_risk_text(risk)}", item.at("risks", risk.risk_id)))
    return out


class RegisterArgs(ScopeArgs):
    kind: Literal["ISSUE", "CHANGE", "DECISION"] | None = Field(
        default=None, description="ISSUE = incidencias, CHANGE = cambios, DECISION = decisiones."
    )
    only_open: bool = Field(default=True, description="Solo lo que sigue abierto.")
    only_overdue: bool = Field(default=False, description="Solo lo que ha pasado de su fecha.")


_KINDS = {
    None: ("asunto", "asuntos", False),
    "ISSUE": ("incidencia", "incidencias", True),
    "CHANGE": ("cambio", "cambios", False),
    "DECISION": ("decisión", "decisiones", True),
}


def _entry_text(box: Toolbox, item: Scoped, entry: RegisterRow) -> str:
    parts = []
    if entry.is_open:
        age = entry.age_days(box.today)
        if age:
            parts.append(f"desde hace {plural(age, 'día', 'días')}")
        if entry.due_date and entry.due_date < box.today:
            parts.append(f"debía cerrarse el {fmt.short_date(entry.due_date)}")
        elif entry.due_date:
            parts.append(f"para el {fmt.short_date(entry.due_date)}")
    else:
        closed = f" el {fmt.short_date(entry.closed_on)}" if entry.closed_on else ""
        parts.append(f"{REGISTER_STATUS[entry.status].lower()}{closed}")
    if entry.severity and entry.kind is RegisterKind.ISSUE:
        parts.append(f"gravedad {_level(entry.severity)}")
    if entry.impact_days:
        parts.append(f"{fmt.signed(entry.impact_days, 'days')} de plazo")
    if entry.impact_cost:
        parts.append(f"{fmt.signed(entry.impact_cost, 'currency', item.currency)} de coste")
    if entry.from_customer:
        parts.append("del cliente")
    if entry.owner:
        parts.append(entry.owner)
    return f"{entry.item_id} · {entry.title.rstrip('.')}: {', '.join(parts) or 'sin detalle'}."


@tool(
    "list_register",
    "Consultando el registro",
    """Incidencias, peticiones de cambio y decisiones del registro del proyecto, con su
    antigüedad, gravedad e impacto.""",
    RegisterArgs,
)
async def list_register(box: Toolbox, args: RegisterArgs) -> ToolOutput:
    projects = box.some(args.project)
    scoped = await box.load(projects)
    found: list[tuple[Scoped, RegisterRow]] = []
    for item in scoped:
        for entry in item.analysis.data.register or ():
            late = entry.is_open and entry.due_date is not None and entry.due_date < box.today
            if (
                (args.kind and entry.kind.value != args.kind)
                or (args.only_open and not entry.is_open)
                or (args.only_overdue and not late)
            ):
                continue
            found.append((item, entry))
    rank = {Level.HIGH: 0, Level.MEDIUM: 1, Level.LOW: 2, None: 3}
    found.sort(
        key=lambda p: (not p[1].is_open, rank[p[1].severity], -(p[1].age_days(box.today) or 0))
    )
    one, many, feminine = _KINDS[args.kind]
    ending = "a" if feminine else "o"
    if args.only_overdue:
        one, many = f"{one} fuera de plazo", f"{many} fuera de plazo"
    elif args.only_open:
        one, many = f"{one} abiert{ending}", f"{many} abiert{ending}s"
    where = box.subject(projects)
    place = scoped[0].at("register") if len(scoped) == 1 else PORTFOLIO
    if not found:
        untracked = [i.name for i in scoped if i.analysis.data.register is None]
        note = f" {untracked[0]} todavía no usa el registro." if len(untracked) == 1 else ""
        return box.listing(f"No constan {many} {where}.{note}", place, [])
    rows = [
        {
            "project": item.project.code,
            "key": entry.item_id,
            "kind": entry.kind.value,
            "title": entry.title,
            "status": REGISTER_STATUS[entry.status],
            "severity": _level(entry.severity),
            "owner": entry.owner,
            "raised_on": entry.raised_on,
            "due_date": entry.due_date,
            "closed_on": entry.closed_on,
            "impact_days": entry.impact_days,
            "impact_cost": entry.impact_cost,
            "from_customer": entry.from_customer,
        }
        for item, entry in found[:MAX_ROWS]
    ]
    out = box.listing(f"Hay {plural(len(found), one, many)} {where}.", place, rows)
    for item, entry in found[:8]:
        prefix = f"{item.name} · " if len(scoped) > 1 else ""
        text = f"{prefix}{_entry_text(box, item, entry)}"
        out.findings.append(box.say(text, item.at("register", entry.item_id)))
    return out
