"""Avisos: a quién se le dice qué, y cuáles no pueden esperar.

La bandeja separa lo que pide una respuesta de lo que solo informa. Esa decisión es
una regla que se puede leer (`is_priority` de cada aviso), no un modelo que ordena.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.context import AppContext
from app.intelligence.grading import plural
from app.intelligence.rag.search import normalize
from app.models import (
    Alert,
    AppUser,
    CommentTarget,
    NoticeKind,
    Notification,
    Project,
    ProjectAccess,
    ProjectRole,
    Task,
    UserRole,
    utcnow,
)
from app.schemas.domain import TaskStatus
from app.services.events import Event

# Pantalla del proyecto donde está cada tipo de elemento.
_VIEWS = {CommentTarget.TASK: "plan", CommentTarget.RISK: "register"}
_NOUN = {
    CommentTarget.TASK: "la tarea",
    CommentTarget.RISK: "el riesgo",
    CommentTarget.REGISTER: "el asunto",
}
_OUTBOX = "inbox_recipients"


@dataclass(frozen=True, slots=True)
class Notice:
    kind: NoticeKind
    title: str
    link: str
    body: str = ""
    project_id: uuid.UUID | None = None
    actor: str | None = None
    is_priority: bool = False
    # Avisos con la misma clave se juntan mientras no se lean.
    group: str = ""
    # Cuándo ocurrió. Sin valor, ahora.
    at: dt.datetime | None = None


def cut(text: str, limit: int) -> str:
    """Una línea que cabe en su columna, sin partir palabras si se puede."""
    plain = " ".join(text.split())
    if len(plain) <= limit:
        return plain
    return plain[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def item_link(project_id: uuid.UUID, target: CommentTarget, key: str = "") -> str:
    base = f"/projects/{project_id}"
    if target is CommentTarget.PROJECT:
        return base
    return f"{base}/{_VIEWS.get(target, 'register')}?item={key}"


async def notify(
    db: AsyncSession, tenant_id: uuid.UUID, recipients: Iterable[uuid.UUID], notice: Notice
) -> None:
    """Deja el aviso en cada bandeja. No confirma: va con el cambio que lo provoca."""
    people = set(recipients)
    if not people:
        return
    waiting: dict[uuid.UUID, Notification] = {}
    if notice.group:
        rows = await db.scalars(
            select(Notification).where(
                Notification.user_id.in_(people),
                Notification.group_key == notice.group,
                Notification.read_at.is_(None),
                Notification.archived_at.is_(None),
            )
        )
        waiting = {n.user_id: n for n in rows}
    title, body, moment = cut(notice.title, 240), cut(notice.body, 400), notice.at or utcnow()
    for user_id in people:
        found = waiting.get(user_id)
        if found is None:
            db.add(
                Notification(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    project_id=notice.project_id,
                    kind=notice.kind,
                    title=title,
                    body=body,
                    link=notice.link,
                    actor=notice.actor,
                    is_priority=notice.is_priority,
                    group_key=notice.group,
                    created_at=moment,
                )
            )
            continue
        found.title, found.body, found.link = title, body, notice.link
        found.actor, found.kind = notice.actor, notice.kind
        found.count += 1
        found.created_at = moment
        # Una mención seguida de otro comentario sigue pidiendo respuesta.
        found.is_priority = found.is_priority or notice.is_priority
    db.info.setdefault(_OUTBOX, set()).update(people)


def flush_notices(context: AppContext, db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Avisa a los dispositivos. Después de confirmar: antes no encontrarían nada."""
    for user_id in db.info.pop(_OUTBOX, ()):
        context.events.publish(tenant_id, Event("inbox", user_id=user_id))


# ── Personas ────────────────────────────────────────────────────────────────
async def audience(db: AsyncSession, project: Project) -> Sequence[AppUser]:
    """Cuentas activas que pueden ver el proyecto."""
    members = select(ProjectAccess.user_id).where(ProjectAccess.project_id == project.id)
    rows = await db.scalars(
        select(AppUser)
        .where(
            AppUser.tenant_id == project.tenant_id,
            AppUser.is_active.is_(True),
            or_(AppUser.role == UserRole.ADMIN, AppUser.id.in_(members)),
        )
        .order_by(AppUser.name)
    )
    return rows.all()


async def project_leads(db: AsyncSession, project: Project) -> set[uuid.UUID]:
    """Quienes responden del proyecto. Si no hay nadie, la administración."""
    owners = set(
        await db.scalars(
            select(ProjectAccess.user_id)
            .join(AppUser, AppUser.id == ProjectAccess.user_id)
            .where(
                ProjectAccess.project_id == project.id,
                ProjectAccess.role == ProjectRole.OWNER,
                AppUser.is_active.is_(True),
            )
        )
    )
    return owners or {u.id for u in await audience(db, project) if u.role == UserRole.ADMIN}


def is_same_person(name: str | None, other: str | None) -> bool:
    """El responsable de una tarea es un nombre escrito, a veces importado de un Excel."""
    return bool(name and other) and normalize(name or "").split() == normalize(other or "").split()


def accounts_of(people: Sequence[AppUser], names: Collection[str]) -> dict[str, set[uuid.UUID]]:
    return {name: {u.id for u in people if is_same_person(u.name, name)} for name in names}


def find_mentions(text: str, people: Sequence[AppUser]) -> list[uuid.UUID]:
    """A quién se nombra con «@Nombre». Gana el nombre más largo: «@Ana Ruiz» no es «@Ana»."""
    plain = normalize(text)
    found: list[uuid.UUID] = []
    for person in sorted(people, key=lambda u: -len(u.name)):
        name = r"\s+".join(re.escape(w) for w in normalize(person.name).split())
        pattern = rf"(?<![\w@])@{name}(?!\w)"
        if name and re.search(pattern, plain):
            same = [u.id for u in people if is_same_person(u.name, person.name)]
            found += [i for i in same if i not in found]
            plain = re.sub(pattern, " ", plain)
    return found


# ── Lo que cambia en un proyecto ────────────────────────────────────────────
async def announce_owner(
    db: AsyncSession,
    principal: Principal,
    project: Project,
    target: CommentTarget,
    items: Sequence[tuple[str, str]],
    owner: str | None,
) -> None:
    """Avisa a quien pasa a ser responsable de uno o varios elementos (código, título)."""
    if not owner or not items:
        return
    people = await audience(db, project)
    recipients = accounts_of(people, [owner])[owner] - {principal.user.id}
    key, title = items[0]
    if len(items) == 1:
        text = f"{principal.user.name} te ha asignado {_NOUN[target]} «{title}»"
        link = item_link(project.id, target, key)
    else:
        many = plural(len(items), "tarea", "tareas")
        text = f"{principal.user.name} te ha asignado {many} en {project.name}"
        link = "/work"
    await notify(
        db,
        project.tenant_id,
        recipients,
        Notice(
            kind=NoticeKind.ASSIGNED,
            title=text,
            body=project.name if len(items) == 1 else ", ".join(t for _, t in items[:5]),
            link=link,
            project_id=project.id,
            actor=principal.user.name,
            is_priority=True,
        ),
    )


async def announce_ready(
    db: AsyncSession, principal: Principal, project: Project, finished: Collection[str]
) -> None:
    """Avisa a quien esperaba: su tarea ya no depende de nada pendiente."""
    if not finished:
        return
    tasks = {t.key: t for t in await db.scalars(select(Task).where(Task.project_id == project.id))}
    closed = {k for k, t in tasks.items() if t.status in (TaskStatus.DONE, TaskStatus.CANCELLED)}
    ready: dict[str, list[Task]] = defaultdict(list)
    for task in tasks.values():
        needs = [d for d in task.depends_on or () if d in tasks]
        if (
            task.owner
            and task.status == TaskStatus.NOT_STARTED
            and set(needs) & set(finished)
            and closed.issuperset(needs)
        ):
            ready[task.owner].append(task)
    if not ready:
        return
    accounts = accounts_of(await audience(db, project), list(ready))
    for owner, mine in ready.items():
        for task in mine:
            cause = next(d for d in task.depends_on if d in finished)
            await notify(
                db,
                project.tenant_id,
                accounts[owner] - {principal.user.id},
                Notice(
                    kind=NoticeKind.READY,
                    title=f"Ya puedes empezar «{task.title}»",
                    body=f"«{tasks[cause].title}» ha terminado en {project.name}.",
                    link=item_link(project.id, CommentTarget.TASK, task.key),
                    project_id=project.id,
                    actor=principal.user.name,
                    is_priority=True,
                ),
            )


async def announce_moves(
    db: AsyncSession, principal: Principal, project: Project, moved: Sequence[tuple[str, str]]
) -> None:
    """Un aviso por persona cuando cambian las fechas de sus tareas: (responsable, título)."""
    mine: dict[str, list[str]] = defaultdict(list)
    for owner, title in moved:
        mine[owner].append(title)
    if not mine:
        return
    accounts = accounts_of(await audience(db, project), list(mine))
    for owner, titles in mine.items():
        many = plural(len(titles), "tarea tuya tiene", "tareas tuyas tienen")
        await notify(
            db,
            project.tenant_id,
            accounts[owner] - {principal.user.id},
            Notice(
                kind=NoticeKind.PLAN,
                title=f"{many} fechas nuevas en {project.name}",
                body=", ".join(titles[:5]),
                link=f"/projects/{project.id}/plan",
                project_id=project.id,
                actor=principal.user.name,
                is_priority=True,
                group=f"plan:{project.id}",
            ),
        )


async def announce_alerts(
    db: AsyncSession, project: Project, alerts: Sequence[Alert], *, dated: bool = False
) -> None:
    """Las alertas nuevas llegan a quien dirige el proyecto. Solo las críticas interrumpen.

    Con `dated`, el aviso lleva la fecha de la alerta en lugar de la de ahora.
    """
    if not alerts:
        return
    leads = await project_leads(db, project)
    for alert in alerts:
        await notify(
            db,
            project.tenant_id,
            leads,
            Notice(
                kind=NoticeKind.ALERT,
                title=f"{project.name}: {alert.title}",
                body=alert.message,
                link=f"/alerts?project={project.id}",
                project_id=project.id,
                is_priority=alert.severity == "CRITICAL",
                group=f"alert:{project.id}:{alert.rule_id}",
                at=alert.created_at if dated else None,
            ),
        )
