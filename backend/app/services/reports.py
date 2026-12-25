"""Informes guardados: quién los ve, quién los cambia y cómo se componen."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.auth.deps import Principal
from app.authz.projects import list_projects, visible_projects
from app.context import AppContext
from app.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from app.models import Project, ProjectAccess, ProjectRole, Report, ReportStatus
from app.reports.blocks import Block, Scope, StatementsBlock, TextBlock
from app.reports.build import Builder
from app.reports.templates import report_templates
from app.schemas.inputs import ReportIn

MAX_BLOCKS = 80
_MAX_LISTED = 300
_BLOCKS: TypeAdapter[list[Block]] = TypeAdapter(list[Block])


def read_blocks(report: Report) -> list[Block]:
    return _BLOCKS.validate_python(report.blocks)


def _excerpt(blocks: Sequence[Block]) -> str:
    for block in blocks:
        text = ""
        if isinstance(block, StatementsBlock) and block.items:
            text = block.items[0].text
        elif isinstance(block, TextBlock):
            text = block.text
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            return f"{text[:277]}…" if len(text) > 280 else text
    return ""


def write_blocks(report: Report, blocks: Sequence[Block]) -> None:
    report.blocks = _BLOCKS.dump_python(list(blocks), mode="json")
    report.excerpt = _excerpt(blocks)


@dataclass(frozen=True, slots=True)
class ReportAccess:
    """Permisos sobre informes, resueltos una vez por petición.

    Un informe lleva dentro los datos de sus proyectos: solo lo abre quien puede
    verlos todos. Retirar el acceso a uno cierra también sus informes.
    """

    principal: Principal
    visible: frozenset[uuid.UUID]
    editable: frozenset[uuid.UUID]
    existing: frozenset[uuid.UUID]

    @classmethod
    async def load(cls, db: AsyncSession, principal: Principal) -> ReportAccess:
        existing = frozenset(
            await db.scalars(select(Project.id).where(Project.tenant_id == principal.tenant.id))
        )
        if principal.is_admin:
            return cls(principal, existing, existing, existing)
        mine = visible_projects(principal).with_only_columns(Project.id)
        editable = select(ProjectAccess.project_id).where(
            ProjectAccess.user_id == principal.user.id,
            ProjectAccess.tenant_id == principal.tenant.id,
            ProjectAccess.role.in_((ProjectRole.OWNER, ProjectRole.EDITOR)),
        )
        return cls(
            principal,
            frozenset(await db.scalars(mine)),
            frozenset(await db.scalars(editable)),
            existing,
        )

    def can_see(self, report: Report) -> bool:
        hidden = {uuid.UUID(str(i)) for i in report.scope} - self.visible
        if not hidden or self.principal.is_admin:
            return True
        # Quien lo hizo lo conserva aunque después se borre un proyecto: nadie le ha
        # retirado el acceso, es que ya no existe.
        return report.created_by == self.principal.user.id and not hidden & self.existing

    def can_edit(self, report: Report) -> bool:
        if not self.principal.can_write:
            return False
        if self.principal.is_admin or report.created_by == self.principal.user.id:
            return True
        return report.project_id in self.editable


async def list_reports(
    db: AsyncSession, access: ReportAccess, project_id: uuid.UUID | None = None
) -> list[Report]:
    query = (
        select(Report)
        .where(Report.tenant_id == access.principal.tenant.id)
        .order_by(Report.updated_at.desc())
        .limit(_MAX_LISTED)
        # La lista no enseña el contenido, y puede pesar.
        .options(defer(Report.blocks))
    )
    if project_id is not None:
        query = query.where(Report.project_id == project_id)
    return [r for r in await db.scalars(query) if access.can_see(r)]


async def require_report(
    db: AsyncSession, access: ReportAccess, report_id: uuid.UUID, *, write: bool = False
) -> Report:
    report = await db.scalar(
        select(Report).where(Report.id == report_id, Report.tenant_id == access.principal.tenant.id)
    )
    if report is None or not access.can_see(report):
        raise NotFoundError("Este informe no existe o no tienes acceso a todos sus proyectos.")
    if write and not access.can_edit(report):
        raise ForbiddenError("Solo tienes permiso de lectura en este informe.")
    return report


def require_draft(report: Report, version: int | None = None) -> None:
    if version is not None and report.version != version:
        raise ConflictError(
            "Alguien ha cambiado este informe mientras lo editabas. Recárgalo antes de guardar.",
            code="version",
        )
    if report.status != ReportStatus.DRAFT:
        raise ConflictError(
            "El informe está cerrado. Vuelve a abrirlo como borrador para cambiarlo.", code="final"
        )


async def report_projects(db: AsyncSession, report: Report) -> list[Project]:
    """Los proyectos del informe que siguen existiendo."""
    ids = [uuid.UUID(str(i)) for i in report.scope]
    rows = await db.scalars(
        select(Project)
        .where(Project.tenant_id == report.tenant_id, Project.id.in_(ids))
        .order_by(Project.code)
    )
    return list(rows)


def file_name(title: str, as_of: dt.date, extension: str) -> str:
    """Nombre de fichero sin acentos ni signos: vale en cualquier sistema."""
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-").lower()[:80] or "informe"
    return f"{slug}-{as_of.isoformat()}.{extension}"


async def _choose(
    db: AsyncSession, principal: Principal, ids: Sequence[uuid.UUID]
) -> list[Project]:
    visible = list(await list_projects(db, principal))
    wanted = set(ids)
    projects = [p for p in visible if p.id in wanted] if ids else visible
    if len(projects) < len(wanted):
        raise ForbiddenError(
            "Alguno de los proyectos no existe o no tienes acceso a él.", code="project_denied"
        )
    if not projects:
        raise InvalidError("Todavía no hay ningún proyecto del que informar.")
    return projects


def _new(
    context: AppContext, principal: Principal, projects: Sequence[Project], scope: Scope
) -> Report:
    return Report(
        tenant_id=principal.tenant.id,
        project_id=projects[0].id if scope == "project" else None,
        scope=[str(p.id) for p in projects],
        as_of=context.today(),
        created_by=principal.user.id,
    )


async def create_report(
    context: AppContext, db: AsyncSession, principal: Principal, body: ReportIn
) -> Report:
    """Calcula la plantilla con los datos de hoy. No confirma la transacción."""
    template = report_templates().get(body.template)
    if template is None:
        raise InvalidError("Esta plantilla no existe.")
    scope = template.scope_for(len(set(body.project_ids)))
    if scope is None:
        raise InvalidError("Esta plantilla es para un solo proyecto. Elige cuál.")
    projects = await _choose(db, principal, body.project_ids)
    report = _new(context, principal, projects, scope)
    report.template = template.key
    report.title = body.title or template.title_for(
        projects[0].name if scope == "project" else None
    )
    report.audience = template.audience if body.audience is None else body.audience
    report.days = body.days or template.days
    builder = await Builder.open(context, principal, projects, scope=scope, days=report.days)
    write_blocks(report, await builder.template(template))
    db.add(report)
    return report


async def open_builder(
    context: AppContext, db: AsyncSession, principal: Principal, report: Report
) -> tuple[Builder, list[Project]]:
    """Para calcular sobre un informe que ya existe, con los proyectos que siguen ahí."""
    projects = [p for p in await report_projects(db, report) if p.archived_at is None]
    if not projects:
        raise ConflictError("Los proyectos de este informe están archivados o ya no existen.")
    scope: Scope = "project" if report.project_id else "portfolio"
    builder = await Builder.open(context, principal, projects, scope=scope, days=report.days)
    return builder, projects


async def reissue_report(
    context: AppContext, db: AsyncSession, principal: Principal, source: Report
) -> Report:
    """Nueva edición: la misma estructura y los mismos textos, con los datos de hoy."""
    builder, projects = await open_builder(context, db, principal, source)
    report = _new(context, principal, projects, "project" if source.project_id else "portfolio")
    report.template, report.title = source.template, source.title
    report.audience, report.days = source.audience, source.days
    write_blocks(report, await builder.refresh(read_blocks(source)))
    db.add(report)
    return report
