"""Documentos de proyecto: alta, consulta y búsqueda.

El fichero original no se guarda, solo su texto troceado y durante el plazo de
retención (docs/04 §4).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Collection
from dataclasses import dataclass

import anyio.to_thread
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import Principal
from app.errors import ConflictError
from app.ingestion.documents.extract import kind_of, read_document
from app.intelligence.rag.search import Hit, rank
from app.models import Document, DocumentChunk, Project, utcnow

# Tope de fragmentos que se comparan en una búsqueda.
_MAX_SCAN = 20_000


@dataclass(frozen=True, slots=True)
class Passage:
    project_id: uuid.UUID
    document: str
    locator: str
    text: str
    is_suspicious: bool


async def store_document(
    db: AsyncSession, principal: Principal, project: Project, name: str, payload: bytes
) -> Document:
    """Lee y trocea el documento. No confirma la transacción."""
    digest = hashlib.sha256(payload).hexdigest()
    if await db.scalar(
        select(Document.id).where(
            Document.project_id == project.id, Document.content_hash == digest
        )
    ):
        raise ConflictError("Este documento ya está en el proyecto.")
    chunks = await anyio.to_thread.run_sync(read_document, name, payload)
    document = Document(
        tenant_id=project.tenant_id,
        project_id=project.id,
        name=name,
        kind=kind_of(name),
        content_hash=digest,
        size_bytes=len(payload),
        chunk_count=len(chunks),
        injection_flag=any(c.is_suspicious for c in chunks),
        uploaded_by=principal.user.id,
    )
    db.add(document)
    await db.flush()
    await db.execute(
        insert(DocumentChunk),
        [
            {
                "tenant_id": project.tenant_id,
                "document_id": document.id,
                "project_id": project.id,
                "ordinal": ordinal,
                "locator": chunk.locator,
                "text": chunk.text,
                "injection_flag": chunk.is_suspicious,
                "created_at": utcnow(),
            }
            for ordinal, chunk in enumerate(chunks)
        ],
    )
    return document


async def search_passages(
    db: AsyncSession, project_ids: Collection[uuid.UUID], query: str, *, limit: int = 6
) -> list[Hit[Passage]]:
    """Busca solo en los proyectos indicados: quien llama ya ha comprobado el acceso."""
    if not project_ids:
        return []
    rows = await db.execute(
        select(
            DocumentChunk.project_id,
            Document.name,
            DocumentChunk.locator,
            DocumentChunk.text,
            DocumentChunk.injection_flag,
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(DocumentChunk.project_id.in_(project_ids))
        .order_by(Document.created_at.desc(), DocumentChunk.ordinal)
        .limit(_MAX_SCAN)
    )
    passages = [Passage(*row) for row in rows]
    return await anyio.to_thread.run_sync(
        lambda: rank(
            query,
            passages,
            # El título del documento también dice de qué trata.
            lambda p: f"{p.document} {p.locator}\n{p.text}",
            is_flagged=lambda p: p.is_suspicious,
            limit=limit,
        )
    )
