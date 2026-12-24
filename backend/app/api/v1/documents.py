"""Documentos de proyecto: actas, contratos y presentaciones que consulta el copiloto."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, File, Query, UploadFile
from sqlalchemy import select

from app.api.v1.common import ApiModel, Message
from app.auth.deps import CurrentUser, Writer
from app.authz.projects import list_projects, require_project
from app.context import Ctx, Db
from app.ingestion.uploads import MAX_BYTES, base_name
from app.intelligence.rag.search import excerpt
from app.models import AppUser, Document
from app.services.documents import search_passages, store_document
from app.services.mutations import child, commit_change, editable_project

router = APIRouter(tags=["documentos"])


class DocumentOut(ApiModel):
    id: uuid.UUID
    name: str
    kind: str
    size_bytes: int
    chunk_count: int
    # El texto parece contener instrucciones para una IA. Se avisa y pesa menos.
    injection_flag: bool
    uploaded_by: str | None
    created_at: dt.datetime
    expires_on: dt.date


class PassageOut(ApiModel):
    project_id: uuid.UUID
    document: str
    locator: str
    excerpt: str
    is_suspicious: bool


def _out(document: Document, author: str | None, retention: int) -> DocumentOut:
    fields = {
        name: getattr(document, name)
        for name in DocumentOut.model_fields
        if name not in ("uploaded_by", "expires_on")
    }
    expires = (document.updated_at + dt.timedelta(days=retention)).date()
    return DocumentOut(**fields, uploaded_by=author, expires_on=expires)


@router.get("/projects/{project_id}/documents")
async def list_documents(
    project_id: uuid.UUID, principal: CurrentUser, context: Ctx, db: Db
) -> list[DocumentOut]:
    project = await require_project(db, principal, project_id)
    rows = await db.execute(
        select(Document, AppUser.name)
        .outerjoin(AppUser, AppUser.id == Document.uploaded_by)
        .where(Document.project_id == project.id)
        .order_by(Document.created_at.desc())
    )
    days = context.settings.chunk_retention_days
    return [_out(document, author, days) for document, author in rows]


@router.post("/projects/{project_id}/documents", status_code=201)
async def add_document(
    project_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    principal: Writer,
    context: Ctx,
    db: Db,
) -> DocumentOut:
    project = await editable_project(db, principal, project_id)
    payload = await file.read(MAX_BYTES + 1)
    name = base_name(file.filename, "documento")
    document = await store_document(db, principal, project, name, payload)
    # Sin el nombre: puede decir tanto como el contenido.
    await commit_change(
        context,
        db,
        principal,
        project,
        "document.added",
        document_id=str(document.id),
        chunks=document.chunk_count,
        flagged=document.injection_flag,
    )
    return _out(document, principal.user.name, context.settings.chunk_retention_days)


@router.delete("/projects/{project_id}/documents/{document_id}")
async def delete_document(
    project_id: uuid.UUID, document_id: uuid.UUID, principal: Writer, context: Ctx, db: Db
) -> Message:
    project = await editable_project(db, principal, project_id)
    document = await child(db, Document, project, document_id)
    await db.delete(document)
    await commit_change(
        context, db, principal, project, "document.deleted", document_id=str(document_id)
    )
    return Message(detail="Documento borrado.")


@router.get("/documents/search")
async def search_documents(
    q: Annotated[str, Query(min_length=2, max_length=300)],
    principal: CurrentUser,
    db: Db,
    project_id: uuid.UUID | None = None,
) -> list[PassageOut]:
    if project_id is not None:
        ids = [(await require_project(db, principal, project_id)).id]
    else:
        ids = [p.id for p in await list_projects(db, principal)]
    return [
        PassageOut(
            project_id=hit.item.project_id,
            document=hit.item.document,
            locator=hit.item.locator,
            excerpt=excerpt(hit.item.text, q),
            is_suspicious=hit.item.is_suspicious,
        )
        for hit in await search_passages(db, ids, q)
    ]
