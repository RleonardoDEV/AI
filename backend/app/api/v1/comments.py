"""Comentarios en un proyecto, en sus elementos o en un informe."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter
from pydantic import StringConstraints, model_validator
from sqlalchemy import select

from app.api.v1.common import ApiModel, Input, Message
from app.auth.deps import CurrentUser, Principal
from app.authz.projects import require_project
from app.context import AppContext, Ctx, Db
from app.errors import ForbiddenError, InvalidError, NotFoundError
from app.models import AppUser, Comment, CommentTarget
from app.schemas.inputs import Key
from app.services import audit
from app.services.comments import (
    ITEMS,
    Place,
    item_place,
    post_comment,
    readers,
    report_place,
    rewrite_comment,
)
from app.services.events import Event
from app.services.inbox import flush_notices
from app.services.reports import ReportAccess, require_report

router = APIRouter(prefix="/comments", tags=["comentarios"])

_MAX_LISTED = 500
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class CommentOut(ApiModel):
    id: uuid.UUID
    target: CommentTarget
    key: str
    text: str
    author_id: uuid.UUID | None
    author: str
    mentions: list[uuid.UUID]
    created_at: dt.datetime
    edited_at: dt.datetime | None


class PersonOut(ApiModel):
    id: uuid.UUID
    name: str


class ThreadOut(ApiModel):
    # A quién se puede mencionar: solo personas que pueden verlo.
    people: list[PersonOut]
    comments: list[CommentOut]


class CommentIn(Input):
    """Sobre un proyecto, un elemento suyo (con `target` y `key`) o un informe."""

    project_id: uuid.UUID | None = None
    report_id: uuid.UUID | None = None
    target: CommentTarget = CommentTarget.PROJECT
    key: Key | None = None
    text: Text

    @model_validator(mode="after")
    def _one_place(self) -> CommentIn:
        if (self.project_id is None) == (self.report_id is None):
            raise ValueError("Indica un proyecto o un informe.")
        needs_key = self.report_id is None and self.target in ITEMS
        if needs_key != (self.key is not None):
            raise ValueError("El código va con una tarea, un riesgo o un asunto.")
        return self


class CommentPatch(Input):
    text: Text


def _out(comment: Comment, author: str | None) -> CommentOut:
    return CommentOut(
        id=comment.id,
        target=CommentTarget(comment.target),
        key=comment.key,
        text=comment.text,
        author_id=comment.author_id,
        author=author or "Cuenta eliminada",
        mentions=[uuid.UUID(m) for m in comment.mentions or ()],
        created_at=comment.created_at,
        edited_at=comment.edited_at,
    )


async def _open(
    db: Db,
    principal: Principal,
    *,
    project_id: uuid.UUID | None,
    report_id: uuid.UUID | None,
    target: CommentTarget = CommentTarget.PROJECT,
    key: str = "",
) -> Place:
    """Comprueba que quien pregunta puede verlo antes de decir si existe."""
    if report_id is not None:
        access = await ReportAccess.load(db, principal)
        return await report_place(db, await require_report(db, access, report_id))
    if project_id is None:
        raise InvalidError("Indica un proyecto o un informe.")
    project = await require_project(db, principal, project_id)
    place = await item_place(db, project, target, key)
    if place is None:
        raise NotFoundError("Este elemento ya no existe.")
    return place


async def _save(
    context: AppContext, db: Db, principal: Principal, project_id: uuid.UUID | None
) -> None:
    await db.commit()
    context.events.publish(principal.tenant.id, Event("comments", project_id))
    flush_notices(context, db, principal.tenant.id)


@router.get("")
async def list_comments(
    principal: CurrentUser,
    db: Db,
    project_id: uuid.UUID | None = None,
    report_id: uuid.UUID | None = None,
) -> ThreadOut:
    """Todos los de un proyecto o los de un informe, del más antiguo al más reciente."""
    place = await _open(db, principal, project_id=project_id, report_id=report_id)
    query = select(Comment, AppUser.name).outerjoin(AppUser, AppUser.id == Comment.author_id)
    if place.report is not None:
        query = query.where(Comment.report_id == place.report.id)
    else:
        query = query.where(Comment.project_id == place.project_id, Comment.report_id.is_(None))
    rows = (await db.execute(query.order_by(Comment.created_at.desc()).limit(_MAX_LISTED))).all()
    return ThreadOut(
        people=[PersonOut(id=p.id, name=p.name) for p in await readers(db, place, principal.user)],
        comments=[_out(comment, author) for comment, author in reversed(rows)],
    )


@router.post("", status_code=201)
async def add_comment(body: CommentIn, principal: CurrentUser, context: Ctx, db: Db) -> CommentOut:
    """Comenta quien puede ver, aunque su cuenta sea de lectura: no cambia ningún dato."""
    place = await _open(
        db,
        principal,
        project_id=body.project_id,
        report_id=body.report_id,
        target=body.target,
        key=body.key or "",
    )
    comment = await post_comment(db, principal.user, place, body.text)
    # Quién comentó y dónde. Lo que dice no sale de su tabla.
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="comment.added",
        project_id=place.project_id,
        target=place.target.value,
        key=place.key,
    )
    await _save(context, db, principal, place.project_id)
    return _out(comment, principal.user.name)


async def _find(db: Db, principal: Principal, comment_id: uuid.UUID) -> Comment:
    comment = await db.scalar(
        select(Comment).where(Comment.id == comment_id, Comment.tenant_id == principal.tenant.id)
    )
    if comment is None:
        raise NotFoundError("Este comentario ya no existe.")
    return comment


@router.patch("/{comment_id}")
async def edit_comment(
    comment_id: uuid.UUID, body: CommentPatch, principal: CurrentUser, context: Ctx, db: Db
) -> CommentOut:
    comment = await _find(db, principal, comment_id)
    if comment.author_id != principal.user.id:
        raise ForbiddenError("Solo puedes cambiar tus propios comentarios.")
    place = await _open(
        db,
        principal,
        project_id=comment.project_id,
        report_id=comment.report_id,
        target=CommentTarget(comment.target),
        key=comment.key,
    )
    await rewrite_comment(db, principal.user, comment, place, body.text)
    await _save(context, db, principal, place.project_id)
    return _out(comment, principal.user.name)


@router.delete("/{comment_id}")
async def delete_comment(
    comment_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> Message:
    comment = await _find(db, principal, comment_id)
    if comment.author_id != principal.user.id and not principal.is_admin:
        raise ForbiddenError("Solo puedes borrar tus propios comentarios.")
    await db.delete(comment)
    await _save(context, db, principal, comment.project_id)
    return Message(detail="Comentario borrado.")
