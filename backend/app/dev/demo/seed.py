"""Espacios de demostración: uno por visita, aislado y con caducidad.

Cada visita trabaja en su copia: puede cambiar lo que quiera sin que nadie más lo
vea, y lo que escriba en el copiloto no queda a la vista de la siguiente. El
cálculo del histórico se hace una vez al día y se reutiliza.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import unicodedata
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.context import AppContext
from app.dev.demo.goals import add_goals
from app.dev.demo.papers import PAPERS, Paper
from app.dev.demo.portfolio import CARMEN, STORIES
from app.dev.demo.routines import add_routines
from app.dev.demo.story import Story, Timeline
from app.dev.demo.talk import AUTHORS, add_talk
from app.ingestion.documents.extract import kind_of, read_document
from app.intelligence.analysis import ProjectAnalysis, analyze
from app.intelligence.evidence import APP_SOURCES
from app.intelligence.health.engine import ProjectData
from app.intelligence.schedule.compare import PlanPhoto, photograph
from app.intelligence.warning.engine import Severity, detect_warnings
from app.models import (
    Alert,
    AlertStatus,
    AppUser,
    AuditLog,
    Baseline,
    BudgetEntry,
    Document,
    DocumentChunk,
    KpiDefinition,
    Project,
    ProjectAccess,
    ProjectRole,
    ProjectSnapshot,
    RegisterItem,
    Resource,
    Risk,
    Task,
    Tenant,
    UserRole,
    utcnow,
)
from app.schemas.domain import TaskStatus
from app.services.alerts import LIVE_STATUSES, add_history, apply_signals
from app.services.dashboards import starter_dashboards
from app.services.inbox import announce_alerts
from app.services.projects import budget_row, register_row, resource_row, risk_row, task_row
from app.services.snapshots import build_snapshot, iso_week
from app.services.workspace import WorkspaceSettings

DEMO_TTL = dt.timedelta(hours=24)
# Con qué persona del guion se entra: dirige los dos proyectos que peor van.
VISITOR = CARMEN
# Tope de copias vivas: al superarlo se retiran las más antiguas.
MAX_DEMOS = 60
_WEEKS = 13
# Los puntos pasados solo necesitan la tendencia: con menos iteraciones basta.
_PAST_ITERATIONS = 500
_CHILDREN: tuple[tuple[str, Any], ...] = (
    ("tasks", Task),
    ("risks", Risk),
    ("register", RegisterItem),
    ("resources", Resource),
    ("budget", BudgetEntry),
)

_CUSTOM_KPIS: tuple[dict[str, Any], ...] = (
    {
        "key": "coste_por_tarea",
        "name": "Coste por tarea terminada",
        "description": "Gasto acumulado repartido entre las tareas ya cerradas.",
        "category": "Personalizados",
        "formula": "ac / tasks_done",
        "unit": "currency",
        "direction": "down",
        "target": 12_000.0,
        "thresholds": {},
    },
    {
        "key": "presion_del_cliente",
        "name": "Asuntos pendientes del cliente",
        "description": "Decisiones y cambios sin resolver por cada diez tareas abiertas.",
        "category": "Personalizados",
        "formula": "10 * (decisions_pending + changes_open) / tasks_open",
        "unit": "number",
        "direction": "down",
        "target": 2.0,
        "thresholds": {"yellow": 4.0, "orange": 7.0, "red": 12.0},
    },
)


@dataclass(frozen=True)
class DemoProject:
    """Filas listas para insertar, sin identificadores de espacio ni de proyecto."""

    fields: dict[str, Any]
    children: Mapping[str, list[dict[str, Any]]]
    snapshots: list[dict[str, Any]]
    alerts: list[dict[str, Any]]
    # (documento, sus fragmentos)
    documents: list[tuple[dict[str, Any], list[dict[str, Any]]]]
    baselines: list[dict[str, Any]]


def _at(day: dt.date, hour: int = 7, minute: int = 30) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=dt.UTC)


INITIAL_PLAN = "Plan inicial"


def initial_plan(timeline: Timeline) -> PlanPhoto | None:
    """La línea base que se guardó al arrancar. None si el proyecto no tiene."""
    if timeline.story.revisions is None:
        return None
    return photograph(
        [task_row(Task(**r)) for r in timeline.tasks(timeline.start)],
        [budget_row(BudgetEntry(**r)) for r in timeline.initial_budget()],
        timeline.target_end,
    )


def project_data(timeline: Timeline, day: dt.date) -> ProjectData:
    """Foto del proyecto en una fecha, con las mismas conversiones que la API."""
    story, plan = timeline.story, initial_plan(timeline)
    register = tuple(register_row(RegisterItem(**r)) for r in timeline.register(day))
    return ProjectData(
        project_name=story.name,
        as_of=day,
        tasks=tuple(task_row(Task(**r)) for r in timeline.tasks(day)),
        risks=tuple(risk_row(Risk(**r)) for r in timeline.risks(day)),
        resources=tuple(resource_row(Resource(**r)) for r in timeline.team()),
        budget=tuple(budget_row(BudgetEntry(**r)) for r in timeline.budget(day)),
        register=register if story.tracks_register else None,
        committed_end=timeline.target_end,
        reference=plan.as_reference(INITIAL_PLAN, timeline.start) if plan else None,
        sources=APP_SOURCES,
    )


def _columns(row: Any, names: Sequence[str]) -> dict[str, Any]:
    return {name: getattr(row, name) for name in names}


def _replay_alerts(
    project: Project,
    past: Sequence[tuple[dt.date, ProjectAnalysis]],
    manager: str,
) -> list[Alert]:
    """Repite el gobierno de alertas semana a semana, como si hubiera ocurrido."""
    points = [(iso_week(day), analysis.metrics) for day, analysis in past]
    alerts: list[Alert] = []
    for index, (day, analysis) in enumerate(past):
        live = {a.rule_id: a for a in alerts if a.status in LIVE_STATUSES}
        signals = {s.rule.id: s for s in detect_warnings(points[: index + 1])}
        # La última foto es la de hoy, que puede abrirse de madrugada.
        now = min(_at(day), utcnow())
        created, _ = apply_signals(project, analysis, signals, live, week=iso_week(day), now=now)
        alerts.extend(created)
        for alert in alerts:
            # Quien dirige el proyecto se da por enterado de lo que no es crítico.
            is_old = day - alert.created_at.date() >= dt.timedelta(days=6)
            if (
                is_old
                and alert.status == AlertStatus.ACTIVE
                and alert.severity != Severity.CRITICAL
            ):
                alert.status = AlertStatus.ACKNOWLEDGED
                add_history(
                    alert, "acknowledged", alert.created_at + dt.timedelta(hours=26), by=manager
                )
    return alerts


def _file(paper: Paper, timeline: Timeline) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Pasa por el mismo lector que un documento subido, detección incluida."""
    payload = paper.render(timeline.today, timeline.target_end).encode()
    chunks = read_document(paper.name, payload)
    added = _at(timeline.today + dt.timedelta(days=paper.added), 10)
    fields = {
        "name": paper.name,
        "kind": kind_of(paper.name),
        "content_hash": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "chunk_count": len(chunks),
        "injection_flag": any(c.is_suspicious for c in chunks),
        "created_at": added,
        "updated_at": added,
    }
    return fields, [
        {
            "ordinal": ordinal,
            "locator": chunk.locator,
            "text": chunk.text,
            "injection_flag": chunk.is_suspicious,
            "created_at": added,
        }
        for ordinal, chunk in enumerate(chunks)
    ]


def build_project(story: Story, today: dt.date) -> DemoProject:
    timeline = Timeline(story, today)
    monday = today - dt.timedelta(days=today.weekday())
    fridays = [monday - dt.timedelta(days=7 * week - 4) for week in range(_WEEKS, 0, -1)]
    days = [d for d in fridays if d >= timeline.start + dt.timedelta(days=7)]

    fields = {
        "code": story.code,
        "name": story.name,
        "client": story.client,
        "category": story.category,
        "description": story.description,
        "manager": story.manager,
        "status": "ACTIVE",
        "start_date": timeline.start,
        "target_end": timeline.target_end,
        "currency": "EUR",
        "is_synthetic": True,
        "tracks_register": story.tracks_register,
    }
    project = Project(id=uuid.uuid4(), tenant_id=uuid.uuid4(), **fields)
    past = [
        (
            day,
            analyze(project_data(timeline, day), seed_name=story.code, iterations=_PAST_ITERATIONS),
        )
        for day in days
    ]
    snapshots = [
        _columns(
            build_snapshot(project, analysis, day),
            ("iso_week", "taken_on", "metrics", "health", "versions"),
        )
        | {"created_at": _at(day)}
        for day, analysis in past
    ]
    current = analyze(project_data(timeline, today), seed_name=story.code)
    alerts = _replay_alerts(project, [*past, (today, current)], story.manager)
    alert_columns = (
        "rule_id",
        "iso_week",
        "severity",
        "title",
        "message",
        "status",
        "payload",
        "history",
        "created_at",
    )
    return DemoProject(
        fields=fields,
        children={
            "tasks": timeline.tasks(today),
            "risks": timeline.risks(today),
            "register": timeline.register(today),
            "resources": timeline.team(),
            "budget": timeline.budget(today),
        },
        snapshots=snapshots,
        alerts=[_columns(a, alert_columns) for a in alerts],
        documents=[_file(paper, timeline) for paper in PAPERS.get(story.code, ())],
        baselines=_baselines(timeline),
    )


def _baselines(timeline: Timeline) -> list[dict[str, Any]]:
    plan = initial_plan(timeline)
    if plan is None:
        return []
    return [
        {
            "name": INITIAL_PLAN,
            "taken_on": timeline.start,
            "is_automatic": False,
            "is_reference": True,
            "data": plan.model_dump(mode="json"),
            "created_at": _at(timeline.start, 9),
        }
    ]


def build_demo(today: dt.date) -> tuple[DemoProject, ...]:
    return tuple(build_project(story, today) for story in STORIES)


def _activity(project: DemoProject, today: dt.date) -> list[dict[str, Any]]:
    """Movimientos de los últimos días, deducidos de los propios datos."""
    since = today - dt.timedelta(days=12)
    rows: list[tuple[dt.date, str, dict[str, Any]]] = []
    for task in project.children["tasks"]:
        if (
            task["status"] is TaskStatus.DONE
            and not task["milestone"]
            and task["actual_end"] > since
        ):
            rows.append(
                (task["actual_end"], "task.updated", {"key": task["key"], "fields": ["status"]})
            )
        elif task["blocked_since"] and task["blocked_since"] > since:
            rows.append(
                (task["blocked_since"], "task.updated", {"key": task["key"], "fields": ["status"]})
            )
    for item in project.children["register"]:
        if item["raised_on"] > since:
            rows.append((item["raised_on"], "register.created", {"key": item["key"]}))
        if item["closed_on"] and item["closed_on"] > since:
            rows.append(
                (item["closed_on"], "register.updated", {"key": item["key"], "fields": ["status"]})
            )
    return [
        {"action": action, "detail": detail, "created_at": _at(day, 9 + index % 8, 7 * index % 60)}
        for index, (day, action, detail) in enumerate(rows)
        if day < today
    ]


def _account(name: str) -> str:
    """«Elena Vidaurre» → «elena.vidaurre»."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return ".".join(plain.lower().split())


async def _insert_people(db: AsyncSession, tenant: Tenant) -> dict[str, AppUser]:
    """Cuentas de quienes dirigen los proyectos y de quienes los comentan.

    La visita entra como una de ellas: así «Mi trabajo» y la bandeja tienen contenido.
    """
    names = dict.fromkeys([VISITOR, *(s.manager for s in STORIES), *AUTHORS])
    people = {
        name: AppUser(
            tenant_id=tenant.id,
            email=f"{_account(name)}@{tenant.id.hex[:12]}.demo.invalid",
            name=name,
            role=UserRole.ADMIN if name == VISITOR else UserRole.MEMBER,
            # Ninguna contraseña da esto: cuentas en uso en las que nadie puede entrar.
            password_hash="!",  # noqa: S106
            last_login_at=utcnow() - dt.timedelta(hours=5 * number),
        )
        for number, name in enumerate(names, start=1)
    }
    db.add_all(people.values())
    await db.flush()
    return people


def _access(story: Story, people: Mapping[str, AppUser]) -> list[dict[str, Any]]:
    """Quien dirige es responsable; el resto del equipo con cuenta puede editar."""
    team = dict.fromkeys([story.manager, *(m.name for m in story.team)])
    return [
        {
            "user_id": people[name].id,
            "role": ProjectRole.OWNER if name == story.manager else ProjectRole.EDITOR,
        }
        for name in team
        if name in people
    ]


async def create_demo(context: AppContext, db: AsyncSession) -> tuple[Tenant, AppUser]:
    """Crea un espacio nuevo con toda la cartera. No confirma la transacción."""
    today = context.today()
    projects = await context.cache.get(("demo", today), partial(build_demo, today))
    await purge_demos(db, keep=MAX_DEMOS - 1)

    tenant = Tenant(name="Consultora Horizonte", is_demo=True, settings=WorkspaceSettings().dump())
    db.add(tenant)
    await db.flush()
    people = await _insert_people(db, tenant)
    visitor = people[VISITOR]
    owned = {"tenant_id": tenant.id}
    db.add_all(KpiDefinition(**owned, **kpi, created_by=visitor.id) for kpi in _CUSTOM_KPIS)
    db.add_all(starter_dashboards(tenant, visitor.id))

    created: dict[str, Project] = {}
    for story, item in zip(STORIES, projects, strict=True):
        project = Project(**owned, **item.fields)
        db.add(project)
        await db.flush()
        created[story.code] = project
        manager = people[story.manager].id
        linked = {**owned, "project_id": project.id}
        activity = [{**row, "user_id": manager} for row in _activity(item, today)]
        papers = [
            ({**fields, "id": uuid.uuid4(), "uploaded_by": manager}, chunks)
            for fields, chunks in item.documents
        ]
        blocks: list[tuple[Any, list[dict[str, Any]]]] = [
            (ProjectAccess, _access(story, people)),
            *((model, item.children[name]) for name, model in _CHILDREN),
            (Baseline, [{**row, "created_by": manager} for row in item.baselines]),
            (ProjectSnapshot, item.snapshots),
            (Alert, item.alerts),
            (AuditLog, activity),
            (Document, [fields for fields, _ in papers]),
            (
                DocumentChunk,
                [{**c, "document_id": fields["id"]} for fields, chunks in papers for c in chunks],
            ),
        ]
        for model, rows in blocks:
            if rows:
                await db.execute(insert(model), [{**row, **linked} for row in rows])
        # Entre proyectos se cede el turno: son cientos de filas seguidas.
        await asyncio.sleep(0)
    await _announce_alerts(db, created)
    children = {s.code: item.children for s, item in zip(STORIES, projects, strict=True)}
    await add_routines(context, db, created, people, children, today)
    await add_talk(db, created, people, today)
    await add_goals(db, created, people, today)
    return tenant, visitor


async def _announce_alerts(db: AsyncSession, projects: Mapping[str, Project]) -> None:
    """Deja en cada bandeja las alertas que siguen sin atender."""
    for project in projects.values():
        rows = await db.scalars(
            select(Alert)
            .where(Alert.project_id == project.id, Alert.status == AlertStatus.ACTIVE)
            .order_by(Alert.created_at)
        )
        await announce_alerts(db, project, rows.all(), dated=True)


async def purge_demos(db: AsyncSession, *, keep: int = MAX_DEMOS) -> int:
    """Borra las copias caducadas y, si hay demasiadas, las más antiguas."""
    rows = (
        await db.execute(
            select(Tenant.id, Tenant.created_at)
            .where(Tenant.is_demo.is_(True))
            .order_by(Tenant.created_at.desc())
        )
    ).all()
    limit = utcnow() - DEMO_TTL
    stale = [
        row.id for position, row in enumerate(rows) if position >= keep or row.created_at < limit
    ]
    if stale:
        await db.execute(delete(Tenant).where(Tenant.id.in_(stale), Tenant.is_demo.is_(True)))
    return len(stale)
