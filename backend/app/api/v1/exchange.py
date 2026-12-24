"""Importación y exportación en Excel."""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Annotated, Literal

import anyio.to_thread
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response

from app.api.v1.common import ApiModel
from app.auth.deps import CurrentUser, Writer
from app.authz.projects import require_project
from app.context import Ctx, Db
from app.errors import InvalidError
from app.ingestion.excel.parser import ParseResult
from app.services.exchange import (
    MAX_BYTES,
    SourceChange,
    apply_import,
    export_workbook,
    preview_changes,
    read_workbook,
    template_workbook,
)
from app.services.mutations import commit_change, editable_project
from app.services.projects import load_project_data

router = APIRouter(tags=["intercambio"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
Source = Literal["project_plan", "risks", "resources", "budget"]
_SAMPLE = 200


class QuarantineOut(ApiModel):
    row_number: int
    reason: str
    field_name: str | None
    raw_value: str | None
    detail: str | None


class SourcePreviewOut(ApiModel):
    source: Source
    sheet_name: str
    header_row: int
    valid_rows: int
    quarantine_ratio: float
    # Por encima del límite, el Health de este bloque pasará a "sin datos".
    is_reliable: bool
    quarantined: list[QuarantineOut]
    missing_columns: list[str]
    unmapped_headers: list[str]
    created: list[str]
    updated: list[str]
    unchanged: int
    absent: list[str]


class ImportPreviewOut(ApiModel):
    filename: str
    sources: list[SourcePreviewOut]


def attachment(content: bytes, name: str, media_type: str) -> Response:
    """Descarga con nombre legible. La versión ASCII es para clientes antiguos."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    safe = re.sub(r"[^A-Za-z0-9 ._()-]+", "_", plain)
    quoted = "".join(
        c
        if c.isascii() and (c.isalnum() or c in "._-")
        else "".join(f"%{b:02X}" for b in c.encode())
        for c in name
    )
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename=\"{safe}\"; filename*=UTF-8''{quoted}"
        },
    )


async def _read(file: UploadFile) -> tuple[str, bytes, dict[str, ParseResult]]:
    # Un byte de más basta para saber que se pasa, sin leerlo entero.
    payload = await file.read(MAX_BYTES + 1)
    if not payload:
        raise InvalidError("El fichero está vacío.")
    results = await anyio.to_thread.run_sync(read_workbook, payload)
    name = re.split(r"[\\/]", file.filename or "")[-1][:200] or "fichero.xlsx"
    return name, payload, results


def _out(change: SourceChange, limit: float) -> SourcePreviewOut:
    result = change.result
    return SourcePreviewOut(
        source=change.source,
        sheet_name=result.sheet_name,
        header_row=result.header_row,
        valid_rows=len(result.rows),
        quarantine_ratio=result.quarantine_ratio,
        is_reliable=result.quarantine_ratio <= limit,
        quarantined=[QuarantineOut.model_validate(q) for q in result.quarantined[:_SAMPLE]],
        missing_columns=list(result.missing_columns),
        unmapped_headers=list(result.unmapped_headers),
        created=list(change.created),
        updated=list(change.updated),
        unchanged=change.unchanged,
        absent=list(change.absent),
    )


@router.get("/import/template", response_class=Response)
async def download_template(_: CurrentUser, context: Ctx) -> Response:
    content = await anyio.to_thread.run_sync(template_workbook, context.today())
    return attachment(content, "Plantilla de proyecto.xlsx", XLSX)


@router.post("/projects/{project_id}/import/preview")
async def preview_import(
    project_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    principal: Writer,
    context: Ctx,
    db: Db,
) -> ImportPreviewOut:
    """Qué se importaría y qué no, sin tocar el proyecto."""
    project = await editable_project(db, principal, project_id)
    name, _, results = await _read(file)
    changes = await preview_changes(db, project, results)
    limit = context.settings.quarantine_ratio_unknown
    return ImportPreviewOut(filename=name, sources=[_out(c, limit) for c in changes])


@router.post("/projects/{project_id}/import")
async def run_import(
    project_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    principal: Writer,
    context: Ctx,
    db: Db,
    sources: Annotated[list[Source], Form(min_length=1)],
    remove_absent: Annotated[bool, Form()] = False,
) -> ImportPreviewOut:
    project = await editable_project(db, principal, project_id)
    name, payload, results = await _read(file)
    chosen: dict[str, ParseResult] = {s: r for s, r in results.items() if s in sources}
    if not chosen:
        raise InvalidError("El fichero no contiene los bloques elegidos.")
    limit = context.settings.quarantine_ratio_unknown
    changes = await preview_changes(db, project, chosen)
    await apply_import(
        db,
        project,
        chosen,
        filename=name,
        payload=payload,
        user_id=principal.user.id,
        remove_absent=remove_absent,
        quarantine_limit=limit,
    )
    await commit_change(context, db, principal, project, "project.imported", sources=sorted(chosen))
    return ImportPreviewOut(filename=name, sources=[_out(c, limit) for c in changes])


@router.get("/projects/{project_id}/export", response_class=Response)
async def export_project(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> Response:
    """Todo el proyecto en un Excel que se puede volver a importar."""
    project = await require_project(db, principal, project_id)
    data = (await load_project_data(db, [project], context.today()))[project.id]
    content = await anyio.to_thread.run_sync(export_workbook, data)
    return attachment(content, f"{project.code} {project.name}.xlsx", XLSX)
