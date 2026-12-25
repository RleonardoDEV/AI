"""De un acta de reunión a tareas, decisiones, riesgos y avances que se confirman."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any, Self

from fastapi import APIRouter
from pydantic import Field, StringConstraints, model_validator

from app.api.v1.common import ApiModel
from app.assistant.apply import apply_change
from app.assistant.minutes import MAX_CHARS, MAX_POINTS, PointKind
from app.assistant.proposals import ProjectChange, describe
from app.auth.deps import Writer
from app.context import Ctx, Db
from app.errors import ConflictError
from app.ingestion.uploads import base_name
from app.models import CommentTarget, Document
from app.schemas.inputs import Input
from app.services.documents import store_document
from app.services.minutes import passages_in, passages_of, read_meeting
from app.services.mutations import child, commit_change, editable_project

router = APIRouter(prefix="/projects/{project_id}/minutes", tags=["actas"])

MinutesText = Annotated[str, StringConstraints(min_length=10, max_length=MAX_CHARS)]


class MinutesIn(Input):
    """El texto pegado o un documento que ya está en el proyecto."""

    text: MinutesText | None = None
    document_id: uuid.UUID | None = None
    # Si falta, se busca en el acta. Las fechas relativas se cuentan desde este día.
    held_on: dt.date | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.text is None) == (self.document_id is None):
            raise ValueError("Pega el texto del acta o elige un documento.")
        return self


class SimilarOut(ApiModel):
    key: str
    title: str


class MinutesItemOut(ApiModel):
    kind: PointKind
    # La frase literal del acta y dónde está.
    quote: str
    locator: str
    title: str
    details: list[tuple[str, str]]
    # Lo que se aplica si se acepta. Se puede cambiar antes de enviarlo.
    item: dict[str, Any]
    notes: tuple[str, ...]
    similar: SimilarOut | None
    is_suggested: bool


class MinutesOut(ApiModel):
    engine: str
    held_on: dt.date
    # Nombre del documento, si se ha leído de uno.
    source: str | None
    items: list[MinutesItemOut]
    notes: tuple[str, ...]


@router.post("")
async def read_minutes(
    project_id: uuid.UUID, body: MinutesIn, principal: Writer, context: Ctx, db: Db
) -> MinutesOut:
    """Señala qué hay que llevar al plan. No cambia nada."""
    project = await editable_project(db, principal, project_id)
    source = None
    if body.document_id is not None:
        document = await child(db, Document, project, body.document_id)
        source, passages = document.name, await passages_of(db, document)
    else:
        passages = await passages_in(body.text or "")
    context.count_ai_call(principal.user.id)
    meeting = await read_meeting(context, db, principal, project, passages, body.held_on)
    items = []
    for found in meeting.items:
        title, details = describe(found.change, meeting.board.data.tasks, project.currency)
        items.append(
            MinutesItemOut(
                kind=found.kind,
                quote=found.quote,
                locator=found.locator,
                title=title,
                # La cita ya se enseña aparte.
                details=[d for d in details if d[0] not in ("Descripción", "Detalle")],
                item={
                    "kind": found.change.kind,
                    **found.change.model_dump(mode="json", exclude_unset=True),
                },
                notes=found.notes,
                similar=SimilarOut.model_validate(found.similar) if found.similar else None,
                is_suggested=found.is_suggested,
            )
        )
    return MinutesOut(
        engine=meeting.engine,
        held_on=meeting.board.held_on,
        source=source,
        items=items,
        notes=meeting.notes,
    )


class SaveIn(Input):
    """Guardar también el acta entre los documentos del proyecto."""

    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    text: MinutesText


class MinutesApplyIn(Input):
    items: Annotated[list[ProjectChange], Field(min_length=1, max_length=MAX_POINTS)]
    save: SaveIn | None = None


class AppliedOut(ApiModel):
    target: CommentTarget
    key: str
    title: str
    is_new: bool


class MinutesAppliedOut(ApiModel):
    applied: list[AppliedOut]
    document_id: uuid.UUID | None


@router.post("/apply")
async def apply_minutes(
    project_id: uuid.UUID, body: MinutesApplyIn, principal: Writer, context: Ctx, db: Db
) -> MinutesAppliedOut:
    """Crea y cambia todo a la vez: si algo no se puede, no se guarda nada."""
    project = await editable_project(db, principal, project_id)
    applied = [
        await apply_change(db, principal, project, item, context.today()) for item in body.items
    ]
    document = None
    if body.save is not None:
        name = f"{base_name(body.save.name, 'Acta').removesuffix('.md')}.md"
        try:
            document = await store_document(db, principal, project, name, body.save.text.encode())
        except ConflictError:
            # Ya estaba guardada: lo que importa son los cambios.
            document = None
    await commit_change(
        context,
        db,
        principal,
        project,
        "minutes.applied",
        created=[a.key for a in applied if a.is_new],
        updated=[a.key for a in applied if not a.is_new],
    )
    return MinutesAppliedOut(
        applied=[AppliedOut.model_validate(a) for a in applied],
        document_id=document.id if document else None,
    )
