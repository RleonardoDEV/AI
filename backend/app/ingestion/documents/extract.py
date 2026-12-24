"""Fragmentos de un documento, cada uno con el lugar donde se puede comprobar."""

from __future__ import annotations

import io
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import PurePath

from docx import Document as WordDocument
from docx.table import Table
from docx.text.paragraph import Paragraph
from pptx import Presentation
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.errors import InvalidError
from app.ingestion.documents.text import clean, has_invisible_text, looks_like_instructions
from app.ingestion.uploads import check_archive, check_size

# Una idea completa cabe en unos mil caracteres; más largo, la cita señala poco.
CHUNK_CHARS = 1000
MAX_CHUNKS = 2000
MAX_PAGES = 600

# (lugar, texto, ¿estaba oculto a la vista?)
Section = tuple[str, str, bool]


@dataclass(frozen=True, slots=True)
class Chunk:
    locator: str
    text: str
    is_suspicious: bool


def _pdf(payload: bytes) -> Iterator[Section]:
    check_size(payload)
    try:
        reader = PdfReader(io.BytesIO(payload))
        if reader.is_encrypted:
            raise InvalidError("El PDF está protegido con contraseña.")
        for number, page in enumerate(reader.pages[:MAX_PAGES], start=1):
            yield f"página {number}", page.extract_text() or "", False
    except (PyPdfError, ValueError, KeyError, RecursionError) as exc:
        raise InvalidError("No se puede leer el PDF. Puede estar dañado.") from exc


def _is_hidden(paragraph: Paragraph) -> bool:
    """Texto oculto o en blanco: nadie lo ve al abrir el documento."""
    for run in paragraph.runs:
        color = run.font.color.rgb if run.font.color and run.font.color.type else None
        if run.text.strip() and (run.font.hidden or str(color) == "FFFFFF"):
            return True
    return False


def _table_text(rows: Iterable[Iterable[str]]) -> str:
    return "\n".join(" | ".join(dict.fromkeys(c.strip() for c in row if c.strip())) for row in rows)


def _docx(payload: bytes) -> Iterator[Section]:
    check_archive(payload, "un documento de Word válido (.docx)")
    try:
        document = WordDocument(io.BytesIO(payload))
    except (KeyError, ValueError) as exc:
        raise InvalidError("No se puede leer el documento de Word.") from exc
    lines: list[str] = []
    locator, hidden = "inicio del documento", False
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            lines.append(_table_text([c.text for c in row.cells] for row in block.rows))
            continue
        style = (block.style.name if block.style else "") or ""
        if block.text.strip() and re.match(r"(Heading|Título|Title)", style):
            yield locator, "\n\n".join(lines), hidden
            locator, lines, hidden = f"«{block.text.strip()[:120]}»", [], False
            continue
        lines.append(block.text)
        hidden = hidden or _is_hidden(block)
    yield locator, "\n\n".join(lines), hidden


def _pptx(payload: bytes) -> Iterator[Section]:
    check_archive(payload, "una presentación válida (.pptx)")
    try:
        deck = Presentation(io.BytesIO(payload))
    except (KeyError, ValueError) as exc:
        raise InvalidError("No se puede leer la presentación.") from exc
    for number, slide in enumerate(deck.slides, start=1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            elif shape.has_table:
                parts.append(_table_text([c.text for c in row.cells] for row in shape.table.rows))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            parts.append(slide.notes_slide.notes_text_frame.text)
        yield f"diapositiva {number}", "\n\n".join(parts), False


def _plain(payload: bytes) -> Iterator[Section]:
    check_size(payload)
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = payload.decode("cp1252", errors="replace")
    if "\x00" in text:
        raise InvalidError("El fichero no contiene texto.")
    lines: list[str] = []
    locator = "inicio del documento"
    for line in text.splitlines():
        heading = re.match(r"#{1,4}\s+(.+)", line)
        if heading:
            yield locator, "\n".join(lines), False
            locator, lines = f"«{heading[1].strip()[:120]}»", []
        else:
            lines.append(line)
    yield locator, "\n".join(lines), False


READERS: dict[str, Callable[[bytes], Iterator[Section]]] = {
    "pdf": _pdf,
    "docx": _docx,
    "pptx": _pptx,
    "txt": _plain,
    "md": _plain,
}


def _split(text: str) -> Iterator[str]:
    """Párrafos agrupados hasta el tamaño máximo. Uno muy largo se corta por frases."""
    current = ""
    pieces = [
        piece
        for paragraph in re.split(r"\n\s*\n", text)
        for piece in (
            [paragraph]
            if len(paragraph) <= CHUNK_CHARS
            else re.findall(
                rf".{{1,{CHUNK_CHARS}}}(?:(?<=[.;:!?])\s|\n|$)|.{{1,{CHUNK_CHARS}}}",
                paragraph,
                re.DOTALL,
            )
        )
        if piece.strip()
    ]
    for piece in pieces:
        if current and len(current) + len(piece) > CHUNK_CHARS:
            yield current.strip()
            current = ""
        current += f"{piece}\n\n"
    if current.strip():
        yield current.strip()


def kind_of(name: str) -> str:
    kind = PurePath(name).suffix.lower().lstrip(".")
    if kind not in READERS:
        raise InvalidError("Formato no admitido. Sube un PDF, Word, PowerPoint o texto.")
    return kind


def read_document(name: str, payload: bytes) -> list[Chunk]:
    chunks: list[Chunk] = []
    for locator, raw, hidden in READERS[kind_of(name)](payload):
        hidden = hidden or has_invisible_text(raw)
        for text in _split(clean(raw)):
            chunks.append(Chunk(locator, text, hidden or looks_like_instructions(text)))
        if len(chunks) > MAX_CHUNKS:
            raise InvalidError("El documento es demasiado largo. Divídelo en partes.")
    if not chunks:
        raise InvalidError(
            "El documento no contiene texto. Si es un escaneo, pásalo antes por un lector OCR."
        )
    return chunks
