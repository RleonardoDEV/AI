"""Informes: crear, editar, redactar y exportar."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

import anyio.to_thread
import structlog
from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app import formatting as fmt
from app.api.v1.common import ApiModel, Input, Message
from app.assistant.answer import plain_text
from app.assistant.figures import unsupported
from app.auth.deps import CurrentUser, Principal, Writer
from app.context import AppContext, Ctx, Db
from app.errors import ConflictError, InvalidError, NotFoundError, UnavailableError
from app.llm.base import LLMError
from app.models import AppUser, Report, ReportStatus
from app.reports.blocks import (
    Block,
    Body,
    ChartBlock,
    HeadingBlock,
    Recipe,
    ReportStatement,
    Scope,
    StatementsBlock,
    TextBlock,
    Title,
    Width,
    new_id,
)
from app.reports.build import rename
from app.reports.document import ReportDocument
from app.reports.narrative import Brief, write_block
from app.reports.render import FORMATS, ExportFormat, render_report
from app.reports.templates import report_templates
from app.reports.topics import TOPICS
from app.schemas.inputs import Audience, ReportIn, ReportTitle
from app.services import audit
from app.services.events import Event
from app.services.reports import (
    MAX_BLOCKS,
    ReportAccess,
    create_report,
    file_name,
    list_reports,
    open_builder,
    read_blocks,
    reissue_report,
    report_projects,
    require_draft,
    require_report,
    write_blocks,
)

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/reports", tags=["informes"])

BlockId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{4,40}$")]


# ── Modelos ─────────────────────────────────────────────────────────────────
class TemplateOut(ApiModel):
    key: str
    name: str
    description: str
    scopes: list[Scope]
    audience: str
    days: int


class TopicOut(ApiModel):
    key: str
    name: str
    description: str
    scopes: list[Scope]


class CatalogOut(ApiModel):
    """De qué se puede componer un informe. KPIs y gráficos tienen su propio catálogo."""

    templates: list[TemplateOut]
    topics: list[TopicOut]


class ReportOut(ApiModel):
    id: uuid.UUID
    title: str
    template: str
    # Vacío = informe de cartera.
    project_id: uuid.UUID | None
    project_count: int
    as_of: dt.date
    days: int
    status: ReportStatus
    audience: str
    excerpt: str
    author: str | None
    can_edit: bool
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


class ReportProjectOut(ApiModel):
    id: uuid.UUID
    code: str
    name: str


class ReportDetailOut(ReportOut):
    projects: list[ReportProjectOut]
    blocks: list[Block]


class TextEdit(Input):
    """Título o párrafo escrito por una persona. Sin `id`, es nuevo."""

    type: Literal["heading", "text"]
    id: BlockId | None = None
    text: Body


class StatementEdit(Input):
    # Posición de la afirmación en el bloque guardado.
    source: int = Field(ge=0)
    text: Annotated[str, StringConstraints(min_length=1, max_length=1200, strip_whitespace=True)]


class KeepEdit(Input):
    """Bloque de datos que sigue en el informe, en la posición en que se envía.

    Se nombra por su identificador: los datos no viajan de vuelta, así que nadie
    puede cambiar una cifra al guardar.
    """

    type: Literal["keep"]
    id: BlockId
    title: Title | None = None
    width: Width | None = None
    items: list[StatementEdit] | None = Field(default=None, max_length=60)


BlockEdit = Annotated[TextEdit | KeepEdit, Field(discriminator="type")]


class ReportPatch(Input):
    version: int
    title: ReportTitle | None = None
    audience: Audience | None = None
    status: ReportStatus | None = None
    # El contenido completo, en orden. Lo que no esté, se quita.
    blocks: list[BlockEdit] | None = Field(default=None, max_length=MAX_BLOCKS)


class VersionIn(Input):
    version: int


class BlockIn(VersionIn):
    recipe: Recipe
    # Posición. Sin ella, al final.
    index: int | None = Field(default=None, ge=0)


class WriteIn(Input):
    instruction: Annotated[str, StringConstraints(max_length=600, strip_whitespace=True)] = ""


# ── Piezas ──────────────────────────────────────────────────────────────────
def _out(report: Report, access: ReportAccess, author: str | None) -> ReportOut:
    return ReportOut(
        id=report.id,
        title=report.title,
        template=report.template,
        project_id=report.project_id,
        project_count=len(report.scope),
        as_of=report.as_of,
        days=report.days,
        status=ReportStatus(report.status),
        audience=report.audience,
        excerpt=report.excerpt,
        author=author,
        can_edit=access.can_edit(report),
        version=report.version,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


async def _names(db: AsyncSession, reports: list[Report]) -> dict[uuid.UUID, str]:
    ids = {r.created_by for r in reports if r.created_by}
    rows = await db.execute(select(AppUser.id, AppUser.name).where(AppUser.id.in_(ids)))
    return {row.id: row.name for row in rows}


async def _detail(db: AsyncSession, report: Report, access: ReportAccess) -> ReportDetailOut:
    names = await _names(db, [report])
    out = _out(report, access, names.get(report.created_by) if report.created_by else None)
    return ReportDetailOut(
        **out.model_dump(),
        projects=[ReportProjectOut.model_validate(p) for p in await report_projects(db, report)],
        blocks=read_blocks(report),
    )


async def _saved(
    context: AppContext, db: AsyncSession, report: Report, access: ReportAccess
) -> ReportDetailOut:
    await db.commit()
    context.events.publish(report.tenant_id, Event("reports", report.project_id))
    return await _detail(db, report, access)


def _record(
    db: AsyncSession, principal: Principal, report: Report, action: str, **more: str
) -> None:
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action=f"report.{action}",
        project_id=report.project_id,
        template=report.template,
        **more,
    )


def _edited_items(block: StatementsBlock, edits: list[StatementEdit]) -> list[ReportStatement]:
    evidence = {c.evidence_id: c.evidence() for c in block.evidence}
    items = []
    for edit in edits:
        if edit.source >= len(block.items):
            raise InvalidError("Una de las afirmaciones ya no está en el informe.")
        item = block.items[edit.source]
        text = plain_text(edit.text)
        if text and text != item.text:
            cited = [evidence[i] for i in item.evidence_ids if i in evidence]
            item = item.model_copy(
                update={"text": text, "edited": True, "unverified": unsupported(text, cited)}
            )
        items.append(item)
    return items


def _edited(blocks: list[Block], edits: list[BlockEdit]) -> list[Block]:
    """Aplica una edición sobre lo guardado. Los datos salen siempre del servidor."""
    current = {b.id: b for b in blocks}
    used: set[str] = set()
    result: list[Block] = []
    for edit in edits:
        if edit.id is not None:
            if edit.id in used:
                raise InvalidError("Un mismo bloque aparece dos veces.")
            used.add(edit.id)
        if isinstance(edit, TextEdit):
            block_id = edit.id or new_id()
            if edit.type == "heading":
                if not edit.text:
                    raise InvalidError("Escribe el título del apartado o quítalo.")
                result.append(HeadingBlock(id=block_id, text=edit.text[:160]))
            else:
                result.append(TextBlock(id=block_id, text=edit.text))
            continue
        block = current.get(edit.id)
        if block is None or isinstance(block, HeadingBlock | TextBlock):
            raise ConflictError("Uno de los bloques ya no está en el informe.", code="version")
        if isinstance(block, StatementsBlock) and edit.items is not None:
            block = block.model_copy(update={"items": _edited_items(block, edit.items)})
        if isinstance(block, ChartBlock):
            block = block.model_copy(deep=True)
            block.width = edit.width or block.width
            if edit.title and edit.title != block.data.title:
                rename(block, edit.title)
        result.append(block)
    return result


# ── Consulta ────────────────────────────────────────────────────────────────
@router.get("/catalog")
async def report_catalog(_: CurrentUser) -> CatalogOut:
    return CatalogOut(
        templates=[TemplateOut.model_validate(t) for t in report_templates().values()],
        topics=[TopicOut.model_validate(t) for t in TOPICS.values()],
    )


@router.get("")
async def get_reports(
    principal: CurrentUser, db: Db, project_id: uuid.UUID | None = None
) -> list[ReportOut]:
    access = await ReportAccess.load(db, principal)
    reports = await list_reports(db, access, project_id)
    names = await _names(db, reports)
    return [_out(r, access, names.get(r.created_by) if r.created_by else None) for r in reports]


@router.get("/{report_id}")
async def get_report(report_id: uuid.UUID, principal: CurrentUser, db: Db) -> ReportDetailOut:
    access = await ReportAccess.load(db, principal)
    return await _detail(db, await require_report(db, access, report_id), access)


# ── Edición ─────────────────────────────────────────────────────────────────
@router.post("", status_code=201)
async def add_report(body: ReportIn, principal: Writer, context: Ctx, db: Db) -> ReportDetailOut:
    report = await create_report(context, db, principal, body)
    _record(db, principal, report, "created")
    return await _saved(context, db, report, await ReportAccess.load(db, principal))


@router.patch("/{report_id}")
async def update_report(
    report_id: uuid.UUID, body: ReportPatch, principal: Writer, context: Ctx, db: Db
) -> ReportDetailOut:
    access = await ReportAccess.load(db, principal)
    report = await require_report(db, access, report_id, write=True)
    changes_content = body.blocks is not None or body.title or body.audience is not None
    if body.status is ReportStatus.DRAFT and report.status != ReportStatus.DRAFT:
        report.status = ReportStatus.DRAFT
        _record(db, principal, report, "reopened")
    if changes_content or report.version != body.version:
        require_draft(report, body.version)
    if body.blocks is not None:
        write_blocks(report, _edited(read_blocks(report), body.blocks))
    report.title = body.title or report.title
    if body.audience is not None:
        report.audience = body.audience
    if body.status is ReportStatus.FINAL and report.status != ReportStatus.FINAL:
        report.status = ReportStatus.FINAL
        _record(db, principal, report, "closed")
    return await _saved(context, db, report, access)


@router.delete("/{report_id}")
async def delete_report(report_id: uuid.UUID, principal: Writer, context: Ctx, db: Db) -> Message:
    access = await ReportAccess.load(db, principal)
    report = await require_report(db, access, report_id, write=True)
    project_id = report.project_id
    _record(db, principal, report, "deleted")
    await db.delete(report)
    await db.commit()
    context.events.publish(principal.tenant.id, Event("reports", project_id))
    return Message(detail="Informe borrado.")


@router.post("/{report_id}/blocks", status_code=201)
async def add_block(
    report_id: uuid.UUID, body: BlockIn, principal: Writer, context: Ctx, db: Db
) -> ReportDetailOut:
    """Añade un bloque calculado con los datos de hoy."""
    access = await ReportAccess.load(db, principal)
    report = await require_report(db, access, report_id, write=True)
    require_draft(report, body.version)
    blocks = read_blocks(report)
    if len(blocks) >= MAX_BLOCKS:
        raise InvalidError(f"Un informe admite hasta {MAX_BLOCKS} bloques.")
    builder, _ = await open_builder(context, db, principal, report)
    block = await builder.block(body.recipe)
    blocks.insert(len(blocks) if body.index is None else body.index, block)
    write_blocks(report, blocks)
    return await _saved(context, db, report, access)


@router.post("/{report_id}/refresh")
async def refresh_report(
    report_id: uuid.UUID, body: VersionIn, principal: Writer, context: Ctx, db: Db
) -> ReportDetailOut:
    """Recalcula los datos con los de hoy. Títulos y párrafos propios se conservan."""
    access = await ReportAccess.load(db, principal)
    report = await require_report(db, access, report_id, write=True)
    require_draft(report, body.version)
    builder, projects = await open_builder(context, db, principal, report)
    write_blocks(report, await builder.refresh(read_blocks(report)))
    report.scope = [str(p.id) for p in projects]
    report.as_of = context.today()
    return await _saved(context, db, report, access)


@router.post("/{report_id}/duplicate", status_code=201)
async def duplicate_report(
    report_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> ReportDetailOut:
    """Nueva edición: la misma estructura y los mismos textos, con los datos de hoy."""
    access = await ReportAccess.load(db, principal)
    source = await require_report(db, access, report_id)
    report = await reissue_report(context, db, principal, source)
    _record(db, principal, report, "created")
    return await _saved(context, db, report, access)


@router.post("/{report_id}/blocks/{block_id}/write")
async def write_with_ai(
    report_id: uuid.UUID,
    block_id: str,
    body: WriteIn,
    principal: Writer,
    context: Ctx,
    db: Db,
) -> ReportDetailOut:
    """Redacta un apartado con el proveedor de IA. Tarda lo que tarde el modelo."""
    if context.llm is None:
        raise InvalidError(
            "Para redactar con IA hace falta configurar un proveedor. El informe ya incluye el "
            "texto del motor propio.",
            code="no_ai",
        )
    access = await ReportAccess.load(db, principal)
    report = await require_report(db, access, report_id, write=True)
    require_draft(report)
    blocks = read_blocks(report)
    block = next((b for b in blocks if b.id == block_id), None)
    if not isinstance(block, StatementsBlock):
        raise NotFoundError("Este apartado no existe o no se puede redactar.")
    projects = await report_projects(db, report)
    subject = (
        projects[0].name if len(projects) == 1 else f"una cartera de {len(projects)} proyectos"
    )
    brief = Brief(subject, fmt.long_date(report.as_of), report.audience, report.days)
    context.count_ai_call(principal.user.id)
    # No se retiene la conexión mientras el modelo escribe.
    await db.close()
    try:
        written = await write_block(context.llm, blocks, block, brief, body.instruction or None)
    except LLMError as exc:
        log.warning("report.model_failed", provider=context.llm.provider, code=exc.code)
        raise UnavailableError(exc.message, code=exc.code) from exc
    return await _replace(context, principal, report_id, written)


async def _replace(
    context: AppContext, principal: Principal, report_id: uuid.UUID, written: StatementsBlock
) -> ReportDetailOut:
    """Cambia solo ese bloque: el resto ha podido editarse mientras se redactaba."""
    for attempt in range(3):
        async with context.db.sessions() as db:
            access = await ReportAccess.load(db, principal)
            report = await require_report(db, access, report_id, write=True)
            require_draft(report)
            blocks = read_blocks(report)
            index = next((i for i, b in enumerate(blocks) if b.id == written.id), None)
            if index is None:
                raise ConflictError("Ese apartado se ha quitado del informe mientras se redactaba.")
            blocks[index] = written
            write_blocks(report, blocks)
            _record(db, principal, report, "written", engine=written.engine)
            try:
                return await _saved(context, db, report, access)
            except StaleDataError:
                if attempt == 2:
                    raise
    raise AssertionError("inalcanzable")


# ── Exportación ─────────────────────────────────────────────────────────────
@router.get("/{report_id}/export", response_class=Response)
async def export_report(
    report_id: uuid.UUID,
    principal: CurrentUser,
    db: Db,
    kind: Annotated[ExportFormat, Query(alias="format")] = "pdf",
) -> Response:
    access = await ReportAccess.load(db, principal)
    report = await require_report(db, access, report_id)
    names = await _names(db, [report])
    document = ReportDocument.of(
        report,
        read_blocks(report),
        workspace=principal.tenant.name,
        projects=[p.name for p in await report_projects(db, report)],
        author=names.get(report.created_by) if report.created_by else None,
        is_demo=principal.tenant.is_demo,
    )
    _record(db, principal, report, "exported", format=kind)
    await db.commit()
    content = await anyio.to_thread.run_sync(render_report, document, kind)
    name = file_name(report.title, report.as_of, kind)
    return Response(
        content,
        media_type=FORMATS[kind],
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )
