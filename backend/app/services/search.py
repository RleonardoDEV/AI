"""Búsqueda global para saltar a cualquier cosa con unas letras.

Se compara en memoria y sin acentos: «migracion» encuentra «Migración». Solo entran
los proyectos que la persona puede ver.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import labels
from app.auth.deps import Principal
from app.authz.projects import list_projects
from app.intelligence.rag.search import normalize
from app.models import (
    CommentTarget,
    Dashboard,
    Document,
    Goal,
    Project,
    RegisterItem,
    Resource,
    Risk,
    Task,
)
from app.schemas.domain import RegisterKind, RiskStatus, TaskStatus
from app.services.goals import can_see
from app.services.inbox import item_link
from app.services.reports import ReportAccess, list_reports

ResultKind = Literal[
    "project", "task", "risk", "register", "person", "document", "report", "dashboard", "goal"
]
# Lo cerrado sigue ahí, pero no delante de lo que está en marcha.
_CLOSED = {"DONE", "CANCELLED", "CLOSED", "RESOLVED", "REJECTED"}
_CLOSED_WEIGHT = 0.6


@dataclass(frozen=True, slots=True)
class SearchResult:
    kind: ResultKind
    title: str
    detail: str
    link: str
    project_id: uuid.UUID | None = None
    key: str | None = None


@dataclass(frozen=True, slots=True)
class _Candidate:
    result: SearchResult
    # Texto que también se busca aunque no sea el título.
    extra: str = ""
    weight: float = 1.0


def _score(words: Sequence[str], phrase: str, candidate: _Candidate) -> float:
    """0 si falta alguna palabra. Más, cuanto más se parece el principio."""
    title, key = normalize(candidate.result.title), normalize(candidate.result.key or "")
    text = f"{key} {title} {normalize(candidate.extra)}"
    tokens = re.findall(r"[a-z0-9]+", text)
    total = 0.0
    for word in words:
        if word in tokens:
            total += 3
        elif any(t.startswith(word) for t in tokens):
            total += 2
        elif word in text:
            total += 0.5
        else:
            return 0.0
    if phrase in (key, title):
        total += 8
    elif title.startswith(phrase):
        total += 4
    return total / len(words) * candidate.weight


async def _tasks(db: AsyncSession, codes: dict[uuid.UUID, str]) -> list[_Candidate]:
    columns = (Task.project_id, Task.key, Task.title, Task.status, Task.owner)
    rows = (await db.execute(select(*columns).where(Task.project_id.in_(codes)))).all()
    return [
        _Candidate(
            SearchResult(
                "task",
                title,
                f"{codes[project]} · {labels.TASK_STATUS[TaskStatus(status)]}",
                item_link(project, CommentTarget.TASK, key),
                project,
                key,
            ),
            f"{codes[project]} {owner or ''}",
            _CLOSED_WEIGHT if status in _CLOSED else 1.0,
        )
        for project, key, title, status, owner in rows
    ]


async def _risks(db: AsyncSession, codes: dict[uuid.UUID, str]) -> list[_Candidate]:
    columns = (Risk.project_id, Risk.key, Risk.description, Risk.status)
    rows = (await db.execute(select(*columns).where(Risk.project_id.in_(codes)))).all()
    return [
        _Candidate(
            SearchResult(
                "risk",
                title,
                f"{codes[project]} · Riesgo · {labels.RISK_STATUS[RiskStatus(status)]}",
                item_link(project, CommentTarget.RISK, key),
                project,
                key,
            ),
            f"{codes[project]} riesgo",
            0.9 * (_CLOSED_WEIGHT if status in _CLOSED else 1.0),
        )
        for project, key, title, status in rows
    ]


async def _register(db: AsyncSession, codes: dict[uuid.UUID, str]) -> list[_Candidate]:
    item = RegisterItem
    columns = (item.project_id, item.key, item.kind, item.title, item.status)
    rows = (await db.execute(select(*columns).where(item.project_id.in_(codes)))).all()
    return [
        _Candidate(
            SearchResult(
                "register",
                title,
                f"{codes[project]} · {labels.REGISTER_KIND[RegisterKind(kind)]}",
                item_link(project, CommentTarget.REGISTER, key),
                project,
                key,
            ),
            f"{codes[project]} {labels.REGISTER_KIND[RegisterKind(kind)]}",
            0.9 * (_CLOSED_WEIGHT if status in _CLOSED else 1.0),
        )
        for project, key, kind, title, status in rows
    ]


async def _people(db: AsyncSession, codes: dict[uuid.UUID, str]) -> list[_Candidate]:
    columns = (Resource.project_id, Resource.name, Resource.role)
    rows = (await db.execute(select(*columns).where(Resource.project_id.in_(codes)))).all()
    return [
        _Candidate(
            SearchResult(
                "person",
                name,
                " · ".join(t for t in (codes[project], role) if t),
                f"/projects/{project}/team?item={quote(name)}",
                project,
            ),
            weight=0.95,
        )
        for project, name, role in rows
    ]


async def _documents(db: AsyncSession, codes: dict[uuid.UUID, str]) -> list[_Candidate]:
    columns = (Document.project_id, Document.name)
    rows = (await db.execute(select(*columns).where(Document.project_id.in_(codes)))).all()
    return [
        _Candidate(
            SearchResult(
                "document",
                name,
                f"{codes[project]} · Documento",
                f"/projects/{project}/documents",
                project,
            )
        )
        for project, name in rows
    ]


async def _shared(db: AsyncSession, principal: Principal) -> list[_Candidate]:
    """Informes, objetivos y paneles, cada uno con su propia regla de acceso."""
    access = await ReportAccess.load(db, principal)
    found = [
        _Candidate(SearchResult("report", r.title, "Informe", f"/reports/{r.id}", r.project_id))
        for r in await list_reports(db, access)
    ]
    goals = await db.scalars(select(Goal).where(Goal.tenant_id == principal.tenant.id))
    found += [
        _Candidate(
            SearchResult("goal", g.name, "Objetivo", f"/goals/{g.id}"),
            weight=_CLOSED_WEIGHT if g.closed_at else 1.1,
        )
        for g in goals
        if can_see(access, g)
    ]
    boards = await db.scalars(
        select(Dashboard).where(
            Dashboard.tenant_id == principal.tenant.id,
            (Dashboard.owner_id == principal.user.id) | Dashboard.is_shared.is_(True),
        )
    )
    return found + [
        _Candidate(SearchResult("dashboard", b.name, "Panel", f"/dashboards/{b.id}"))
        for b in boards
    ]


def _projects(projects: Sequence[Project]) -> Iterator[_Candidate]:
    for p in projects:
        yield _Candidate(
            SearchResult(
                "project",
                p.name,
                " · ".join(t for t in (p.code, p.client) if t),
                f"/projects/{p.id}",
                p.id,
                p.code,
            ),
            f"{p.client or ''} {p.category or ''} {p.manager or ''}",
            1.6,
        )


async def search_everything(
    db: AsyncSession, principal: Principal, query: str, limit: int = 20
) -> list[SearchResult]:
    phrase = " ".join(normalize(query).split())
    words = re.findall(r"[a-z0-9]+", phrase)
    if not words:
        return []
    projects = await list_projects(db, principal)
    codes = {p.id: p.code for p in projects}
    candidates = [*_projects(projects), *await _shared(db, principal)]
    for load in (_tasks, _risks, _register, _people, _documents):
        candidates += await load(db, codes)
    scored = ((_score(words, phrase, c), c.result) for c in candidates)
    best = sorted((pair for pair in scored if pair[0] > 0), key=lambda x: (-x[0], x[1].title))
    return [result for _, result in best[:limit]]
