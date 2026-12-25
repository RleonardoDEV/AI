"""Conversación sobre un proyecto, uno de sus elementos o un informe."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AppUser,
    Comment,
    CommentTarget,
    NoticeKind,
    Project,
    RegisterItem,
    Report,
    Risk,
    Task,
    UserRole,
    utcnow,
)
from app.services.inbox import (
    Notice,
    accounts_of,
    audience,
    cut,
    find_mentions,
    item_link,
    notify,
    project_leads,
)

# Lo que se puede comentar dentro de un proyecto y de dónde sale su nombre.
ITEMS: dict[CommentTarget, tuple[Any, str]] = {
    CommentTarget.TASK: (Task, "title"),
    CommentTarget.RISK: (Risk, "description"),
    CommentTarget.REGISTER: (RegisterItem, "title"),
}


@dataclass(frozen=True, slots=True)
class Place:
    """Dónde se comenta. Quien la construye ya ha comprobado el acceso."""

    target: CommentTarget
    title: str
    key: str = ""
    owner: str = ""
    project: Project | None = None
    report: Report | None = None

    @property
    def project_id(self) -> uuid.UUID | None:
        return self.project.id if self.project else None

    @property
    def link(self) -> str:
        if self.report is not None:
            return f"/reports/{self.report.id}"
        assert self.project is not None
        return item_link(self.project.id, self.target, self.key)


async def item_place(
    db: AsyncSession, project: Project, target: CommentTarget, key: str
) -> Place | None:
    if target not in ITEMS:
        return Place(CommentTarget.PROJECT, project.name, project=project)
    model, column = ITEMS[target]
    item = await db.scalar(select(model).where(model.project_id == project.id, model.key == key))
    if item is None:
        return None
    return Place(target, getattr(item, column), key, item.owner or "", project)


async def report_place(db: AsyncSession, report: Report) -> Place:
    project = await db.get(Project, report.project_id) if report.project_id else None
    return Place(CommentTarget.REPORT, report.title, project=project, report=report)


async def readers(db: AsyncSession, place: Place, author: AppUser) -> Sequence[AppUser]:
    """Quién puede leer el comentario. En un informe de cartera, la administración."""
    if place.project is not None:
        return await audience(db, place.project)
    rows = await db.scalars(
        select(AppUser)
        .where(
            AppUser.tenant_id == author.tenant_id,
            AppUser.is_active.is_(True),
            (AppUser.role == UserRole.ADMIN) | (AppUser.id == author.id),
        )
        .order_by(AppUser.name)
    )
    return rows.all()


async def _followers(db: AsyncSession, place: Place, owners: set[uuid.UUID]) -> set[uuid.UUID]:
    """Quien ya participa en la conversación o responde de lo que se comenta."""
    interested: set[uuid.UUID | None] = {*owners}
    if place.report is not None:
        thread = Comment.report_id == place.report.id
        interested.add(place.report.created_by)
    else:
        assert place.project is not None
        thread = (
            (Comment.project_id == place.project.id)
            & Comment.report_id.is_(None)
            & (Comment.target == place.target)
            & (Comment.key == place.key)
        )
        if place.target is CommentTarget.PROJECT:
            interested |= await project_leads(db, place.project)
    interested |= set(await db.scalars(select(Comment.author_id).where(thread)))
    return {person for person in interested if person is not None}


async def _announce(
    db: AsyncSession,
    author: AppUser,
    comment: Comment,
    place: Place,
    groups: Sequence[tuple[NoticeKind, set[uuid.UUID], bool]],
) -> None:
    subject = f"«{cut(place.title, 120)}»"
    where = place.report.id if place.report else place.project_id
    for kind, recipients, is_priority in groups:
        verb = "te menciona en" if kind is NoticeKind.MENTION else "comenta"
        await notify(
            db,
            author.tenant_id,
            recipients - {author.id},
            Notice(
                kind=kind,
                title=f"{author.name} {verb} {subject}",
                body=comment.text,
                link=place.link,
                project_id=place.project_id,
                actor=author.name,
                is_priority=is_priority,
                group=f"comment:{where}:{comment.target}:{comment.key}",
                at=comment.edited_at or comment.created_at,
            ),
        )


async def post_comment(
    db: AsyncSession, author: AppUser, place: Place, text: str, at: dt.datetime | None = None
) -> Comment:
    """Guarda el comentario y avisa a quien toca. No confirma la transacción.

    Una mención, o un comentario en algo que es de uno, pide respuesta. A quien solo
    participa en la conversación se le informa.
    """
    people = await readers(db, place, author)
    owners = accounts_of(people, [place.owner])[place.owner] if place.owner else set()
    followers = await _followers(db, place, owners) & {p.id for p in people}
    found = find_mentions(text, people)
    mentioned = set(found)
    moment = at or utcnow()
    comment = Comment(
        tenant_id=author.tenant_id,
        project_id=place.project_id,
        report_id=place.report.id if place.report else None,
        target=place.target,
        key=place.key,
        author_id=author.id,
        text=text,
        mentions=[str(i) for i in found],
        created_at=moment,
        updated_at=moment,
    )
    db.add(comment)
    rest = followers - mentioned
    groups = (
        (NoticeKind.MENTION, mentioned, True),
        (NoticeKind.COMMENT, rest & owners, True),
        (NoticeKind.COMMENT, rest - owners, False),
    )
    await _announce(db, author, comment, place, groups)
    return comment


async def rewrite_comment(
    db: AsyncSession, author: AppUser, comment: Comment, place: Place, text: str
) -> None:
    """Corregir una errata no vuelve a avisar; añadir a alguien, sí."""
    before = {uuid.UUID(m) for m in comment.mentions}
    now = find_mentions(text, await readers(db, place, author))
    comment.text, comment.edited_at = text, utcnow()
    comment.mentions = [str(i) for i in now]
    await _announce(db, author, comment, place, [(NoticeKind.MENTION, set(now) - before, True)])
