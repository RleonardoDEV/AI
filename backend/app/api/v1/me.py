"""Lo propio de cada persona: su trabajo, su búsqueda y las claves que concede."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from pydantic import Field, StringConstraints
from sqlalchemy import delete, func, select

from app.api.v1.common import ApiModel, Input, Message
from app.auth.deps import CurrentUser
from app.authz.projects import list_projects
from app.context import Ctx, Db
from app.errors import ConflictError, NotFoundError
from app.intelligence.mywork import WorkGroup, WorkItem
from app.models import PersonalToken, Project, ProjectStatus, TokenKind
from app.schemas.domain import Level
from app.services import audit
from app.services.ics import project_events, render_calendar
from app.services.projects import analyze_projects
from app.services.search import ResultKind, search_everything
from app.services.tokens import MAX_TOKENS, issue_token, resolve_token
from app.services.work import personal_work
from app.web import public_origin

router = APIRouter(tags=["personal"])


# ── Mi trabajo ──────────────────────────────────────────────────────────────
class WorkItemOut(ApiModel):
    project_id: uuid.UUID
    project_code: str
    project_name: str
    kind: Literal["task", "risk", "issue", "change", "decision"]
    key: str
    title: str
    status: str
    group: WorkGroup
    due: dt.date | None
    start: dt.date | None
    expected: dt.date | None
    priority: Level | None
    progress_pct: float | None
    critical: bool
    milestone: bool
    blocked_reason: str | None
    waiting_for: list[str]
    holding: int
    why: str | None

    @classmethod
    def of(cls, project: Project, item: WorkItem) -> WorkItemOut:
        own = {"project_id", "project_code", "project_name"}
        return cls(
            project_id=project.id,
            project_code=project.code,
            project_name=project.name,
            **{name: getattr(item, name) for name in cls.model_fields if name not in own},
        )


class DoneItemOut(ApiModel):
    project_id: uuid.UUID
    project_code: str
    key: str
    title: str
    on: dt.date


class MyWorkOut(ApiModel):
    as_of: dt.date
    since: dt.date
    # Por dónde empezar, con el motivo de cada una. Como mucho tres.
    focus: list[WorkItemOut]
    items: list[WorkItemOut]
    done: list[DoneItemOut]
    # Resumen del día en texto, para pegarlo donde haga falta.
    standup: str


@router.get("/me/work")
async def read_my_work(principal: CurrentUser, context: Ctx, db: Db) -> MyWorkOut:
    """Lo que está a nombre de esta persona en todos sus proyectos."""
    work = await personal_work(context, db, principal)
    return MyWorkOut(
        as_of=work.as_of,
        since=work.since,
        focus=[WorkItemOut.of(p, i) for p, i in work.focus],
        items=[WorkItemOut.of(p, i) for p, i in work.items],
        done=[
            DoneItemOut(project_id=p.id, project_code=p.code, key=d.key, title=d.title, on=d.on)
            for p, d in work.done
        ],
        standup=work.standup(),
    )


# ── Búsqueda global ─────────────────────────────────────────────────────────
class SearchOut(ApiModel):
    kind: ResultKind
    title: str
    detail: str
    link: str
    project_id: uuid.UUID | None
    key: str | None


@router.get("/search")
async def search(
    q: Annotated[str, Query(min_length=1, max_length=120)],
    principal: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[SearchOut]:
    return [SearchOut.model_validate(r) for r in await search_everything(db, principal, q, limit)]


# ── Claves personales ───────────────────────────────────────────────────────
class TokenOut(ApiModel):
    id: uuid.UUID
    kind: TokenKind
    name: str
    hint: str
    created_at: dt.datetime
    last_used_at: dt.datetime | None
    expires_at: dt.datetime | None


class NewTokenOut(ApiModel):
    token: TokenOut
    # Se enseña una sola vez: en la base solo queda su hash.
    secret: str
    # Dirección lista para pegar en la otra aplicación.
    url: str


class TokenIn(Input):
    kind: TokenKind
    name: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    # Sin valor, no caduca. Un calendario se suscribe una vez y se olvida.
    days: Literal[30, 90, 365] | None = Field(default=90)


@router.get("/me/tokens")
async def list_tokens(principal: CurrentUser, db: Db) -> list[TokenOut]:
    rows = await db.scalars(
        select(PersonalToken)
        .where(PersonalToken.user_id == principal.user.id)
        .order_by(PersonalToken.created_at.desc())
    )
    return [TokenOut.model_validate(t) for t in rows]


@router.post("/me/tokens", status_code=201)
async def add_token(
    body: TokenIn, request: Request, principal: CurrentUser, context: Ctx, db: Db
) -> NewTokenOut:
    count = await db.scalar(select(func.count()).where(PersonalToken.user_id == principal.user.id))
    if (count or 0) >= MAX_TOKENS:
        raise ConflictError("Ya tienes muchas claves. Borra alguna que no uses.")
    token, secret = issue_token(db, principal, body.kind, body.name, body.days)
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="token.created",
        kind=body.kind.value,
    )
    await db.commit()
    origin = public_origin(request, context.settings)
    path = "/mcp" if body.kind is TokenKind.MCP else f"/api/v1/calendar/{secret}.ics"
    return NewTokenOut(token=TokenOut.model_validate(token), secret=secret, url=f"{origin}{path}")


@router.delete("/me/tokens/{token_id}")
async def delete_token(token_id: uuid.UUID, principal: CurrentUser, db: Db) -> Message:
    gone = await db.scalar(
        delete(PersonalToken)
        .where(PersonalToken.id == token_id, PersonalToken.user_id == principal.user.id)
        .returning(PersonalToken.kind)
    )
    if gone is None:
        raise NotFoundError("Esta clave ya no existe.")
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="token.deleted",
        kind=gone,
    )
    await db.commit()
    return Message(detail="Clave borrada. Lo que la usaba deja de funcionar.")


# ── Calendario ──────────────────────────────────────────────────────────────
@router.get("/calendar/{secret}.ics", response_class=Response)
async def read_calendar(secret: str, request: Request, context: Ctx, db: Db) -> Response:
    """Las aplicaciones de calendario no saben enviar cabeceras: la clave va en la dirección.

    Solo da fechas y títulos, y se revoca borrándola.
    """
    principal = await resolve_token(db, secret, TokenKind.CALENDAR)
    if principal is None:
        raise NotFoundError("Este calendario no existe o ya no está disponible.")
    projects = [p for p in await list_projects(db, principal) if p.status != ProjectStatus.CLOSED]
    analyses = await analyze_projects(context, db, principal.tenant, projects)
    events = [e for p in projects for e in project_events(p, analyses[p.id], principal.user.name)]
    return Response(
        render_calendar(events, public_origin(request, context.settings)),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'inline; filename="atalaya.ics"'},
    )
