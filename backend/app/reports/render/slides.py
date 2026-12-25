"""Qué va en cada diapositiva.

Se decide antes de dibujar y midiendo el texto: lo que no cabe pasa a la siguiente,
nunca se sale ni se encoge hasta no poder leerse. Todo está en puntos.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from app.charts.spec import ChartType
from app.reports.blocks import (
    Block,
    ChartBlock,
    HealthBlock,
    KpisBlock,
    StatementsBlock,
    TextBlock,
)
from app.reports.document import ReportDocument, Section, Source, tag
from app.reports.plot import is_drawable
from app.reports.render.tables import TableData, fit_columns, table_data
from app.reports.theme import DISPLAY, STRONG, TEXT, text_width

WIDTH, HEIGHT = 960.0, 540.0
MARGIN = 44.0
BODY = WIDTH - 2 * MARGIN
TOP, BOTTOM = 96.0, 492.0
GAP = 30.0
# Texto a la izquierda y gráficos a la derecha.
SIDE = 424.0
COLUMN = BODY - SIDE - GAP
LEAD, POINT, NOTE = 18.0, 14.0, 11.0
CELL, HEAD = 12.0, 11.0
ROW = 27.0
# Alto de una fila de indicadores, con su separación.
KPI_BAND = 118.0
# Fuentes por columna, en dos columnas.
SOURCE_ROWS = 20
_READABLE = 760.0
_ROWS = 12

Level = Literal["lead", "point", "step", "body"]
INDENT: dict[Level, float] = {"lead": 0, "body": 0, "point": 14, "step": 32}


@dataclass(frozen=True, slots=True)
class Paragraph:
    text: str
    level: Level
    # Fuentes citadas.
    numbers: tuple[int, ...] = ()
    mark: str | None = None

    @property
    def size(self) -> float:
        return LEAD if self.level == "lead" else POINT


@dataclass(frozen=True, slots=True)
class TextSlide:
    title: str
    paragraphs: tuple[Paragraph, ...]
    width: float
    # Un texto corto se escribe más grande. 1 = el tamaño del patrón.
    scale: float = 1
    # Uno o dos gráficos, o una tabla pequeña.
    side: tuple[ChartBlock, ...] = ()
    # Indicadores encima del texto.
    kpis: KpisBlock | None = None


@dataclass(frozen=True, slots=True)
class ChartsSlide:
    title: str
    charts: tuple[ChartBlock, ...]
    # El título de la diapositiva ya es el del gráfico.
    is_named: bool = False


@dataclass(frozen=True, slots=True)
class StateSlide:
    """Indicadores y salud, juntos si caben."""

    title: str
    kpis: KpisBlock | None = None
    health: HealthBlock | None = None


@dataclass(frozen=True, slots=True)
class TableSlide:
    title: str
    block: ChartBlock
    table: TableData
    widths: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class SourcesSlide:
    title: str
    sources: tuple[Source, ...]
    notes: tuple[str, ...]


Slide = TextSlide | ChartsSlide | StateSlide | TableSlide | SourcesSlide


# ── Medidas ─────────────────────────────────────────────────────────────────
def line_count(text: str, size: float, width: float, face: str = TEXT) -> int:
    """Líneas que ocupa. Archivo es más ancha que Calibri: el cálculo peca de prudente."""
    lines, used = 1, 0.0
    space = text_width(" ", size, face)
    for word in text.split():
        w = text_width(word, size, face)
        if used and used + space + w > width:
            lines, used = lines + 1, w
        else:
            used += (space if used else 0) + w
    return lines


def paragraph_height(paragraph: Paragraph, width: float, scale: float = 1) -> float:
    text = paragraph.text + (f"   {paragraph.mark}" if paragraph.mark else "")
    size = paragraph.size * scale
    lines = line_count(text, size, width - INDENT[paragraph.level])
    return lines * size * 1.2 + (10 if paragraph.level == "lead" else 6) * scale


def _scale(paragraphs: Sequence[Paragraph], width: float, room: float) -> float:
    """El mayor tamaño con el que el texto sigue dejando aire en la diapositiva."""
    for scale in (1.4, 1.3, 1.2, 1.1):
        if sum(paragraph_height(p, width, scale) for p in paragraphs) <= 0.86 * room:
            return scale
    return 1


def measure_cell(text: str, is_title: bool) -> float:
    return text_width(text, HEAD if is_title else CELL, STRONG if is_title else TEXT)


# ── Reparto ─────────────────────────────────────────────────────────────────
def _paragraphs(document: ReportDocument, block: StatementsBlock | TextBlock) -> list[Paragraph]:
    if isinstance(block, TextBlock):
        return [Paragraph(t.strip(), "body") for t in block.text.split("\n") if t.strip()]
    found = []
    for index, item in enumerate(block.items):
        level: Level = "point"
        if index == 0:
            level = "lead"
        elif document.is_next_step(block, index):
            level = "step"
        cited = tuple(document.cited(block, item))
        found.append(Paragraph(item.text, level, cited, tag(item)))
    return found


def _is_table(block: Block) -> bool:
    return isinstance(block, ChartBlock) and block.data.type in (ChartType.TABLE, ChartType.LIST)


def _is_low(block: ChartBlock) -> bool:
    """¿Se lee bien con poca altura?"""
    data = block.data
    if data.type is ChartType.HBAR:
        return len(data.categories) <= 4
    if data.type is ChartType.HEATMAP:
        return len(data.series) <= 4
    return data.type is not ChartType.SCATTER and len(data.series) <= 5


def _fits_beside(block: ChartBlock) -> bool:
    if not _is_table(block):
        return is_drawable(block.data) and len(block.data.categories) <= 14
    table = table_data(block.data)
    if not table.rows or len(table.rows) > 8:
        return False
    natural = fit_columns(table, 10_000, measure_cell, 14, icon=16)
    # Con ese ancho sobra sitio: lo que pide de verdad es la parte proporcional.
    wanted = [
        max(measure_cell(row[i].text, False) for row in table.rows) + 14
        for i in range(len(natural))
    ]
    return sum(wanted) <= SIDE


def _take_side(blocks: list[Block]) -> tuple[ChartBlock, ...]:
    """Saca de la lista lo que puede ir al lado del texto."""
    following = [b for b in blocks[:2] if isinstance(b, ChartBlock)]
    if not following or not isinstance(blocks[0], ChartBlock):
        return ()
    first = following[0]
    is_pair = len(following) == 2 and all(b.width == "half" and not _is_table(b) for b in following)
    if is_pair:
        if not all(is_drawable(b.data) and _is_low(b) for b in following):
            return ()
        del blocks[:2]
        return tuple(following)
    if not _fits_beside(first):
        return ()
    del blocks[:1]
    return (first,)


def _pages(paragraphs: Sequence[Paragraph], widths: Iterator[float]) -> Iterator[list[Paragraph]]:
    """Reparte los párrafos. Una sugerencia no se separa de lo que la motiva."""
    groups: list[list[Paragraph]] = []
    for paragraph in paragraphs:
        if paragraph.level == "step" and groups:
            groups[-1].append(paragraph)
        else:
            groups.append([paragraph])
    width = next(widths)
    page: list[Paragraph] = []
    used = 0.0
    for group in groups:
        height = sum(paragraph_height(p, width) for p in group)
        if page and used + height > BOTTOM - TOP:
            yield page
            page, used, width = [], 0.0, next(widths)
            height = sum(paragraph_height(p, width) for p in group)
        page += group
        used += height
    if page:
        yield page


def _take_kpis(blocks: list[Block], paragraphs: Sequence[Paragraph]) -> KpisBlock | None:
    """Los indicadores que siguen a un texto corto van con él. Con la salud, van aparte."""
    if not blocks or not isinstance(blocks[0], KpisBlock) or len(blocks[0].items) > 4:
        return None
    if len(blocks) > 1 and isinstance(blocks[1], HealthBlock):
        return None
    if sum(paragraph_height(p, _READABLE) for p in paragraphs) > BOTTOM - TOP - KPI_BAND:
        return None
    return blocks.pop(0)  # type: ignore[return-value]


def _text(
    title: str,
    paragraphs: list[Paragraph],
    side: tuple[ChartBlock, ...],
    kpis: KpisBlock | None,
) -> Iterator[TextSlide]:
    def widths() -> Iterator[float]:
        yield COLUMN if side else _READABLE
        while True:
            yield _READABLE

    pages = list(_pages(paragraphs, widths()))
    for index, page in enumerate(pages):
        is_first = index == 0
        width = COLUMN if side and is_first else BODY
        room = BOTTOM - TOP - (KPI_BAND if kpis else 0)
        # Las diapositivas de un mismo texto van todas al mismo tamaño.
        scale = _scale(page, width, room) if len(pages) == 1 else 1
        yield TextSlide(
            title=title if is_first else f"{title} (continuación)",
            paragraphs=tuple(page),
            width=_READABLE if width == BODY and scale == 1 else width,
            scale=scale,
            side=side if is_first else (),
            kpis=kpis if is_first else None,
        )


def _tables(block: ChartBlock) -> Iterator[Slide]:
    table = table_data(block.data)
    widths = tuple(fit_columns(table, BODY, measure_cell, 16, icon=16))
    pages = [table.rows[i : i + _ROWS] for i in range(0, len(table.rows), _ROWS)] or [[]]
    for index, rows in enumerate(pages):
        title = block.data.title if index == 0 else f"{block.data.title} (continuación)"
        yield TableSlide(title, block, replace(table, rows=rows), widths)


def _state(
    document: ReportDocument, title: str, first: KpisBlock | HealthBlock, blocks: list[Block]
) -> Iterator[Slide]:
    kpis = first if isinstance(first, KpisBlock) else None
    health = first if isinstance(first, HealthBlock) else None
    if blocks:
        if kpis is None and isinstance(blocks[0], KpisBlock):
            kpis = blocks.pop(0)  # type: ignore[assignment]
        elif health is None and isinstance(blocks[0], HealthBlock):
            health = blocks.pop(0)  # type: ignore[assignment]
    is_long = health is not None and len(health.rows) > 8
    is_tall = kpis is not None and len(kpis.items) > 4
    if kpis is not None and health is not None and not (is_long or is_tall):
        yield StateSlide(title, kpis, health)
        return
    if kpis is not None:
        yield StateSlide("Indicadores", kpis)
    if health is not None:
        name = "Salud de los proyectos" if document.is_portfolio else "Salud del proyecto"
        for start in range(0, len(health.rows), _ROWS):
            page = health.model_copy(update={"rows": health.rows[start : start + _ROWS]})
            yield StateSlide(name if start == 0 else f"{name} (continuación)", None, page)


def _section(document: ReportDocument, section: Section) -> Iterator[Slide]:
    title = section.heading or "Resumen"
    blocks: list[Block] = list(section.blocks)
    is_used = False
    while blocks:
        block = blocks.pop(0)
        match block:
            case StatementsBlock() | TextBlock():
                paragraphs = _paragraphs(document, block)
                while blocks and isinstance(blocks[0], TextBlock):
                    paragraphs += _paragraphs(document, blocks.pop(0))  # type: ignore[arg-type]
                kpis = _take_kpis(blocks, paragraphs)
                yield from _text(title, paragraphs, () if kpis else _take_side(blocks), kpis)
                is_used = True
            case KpisBlock() | HealthBlock():
                yield from _state(document, "Estado e indicadores", block, blocks)
            case ChartBlock() if _is_table(block):
                yield from _tables(block)
            case ChartBlock():
                following = blocks[0] if blocks else None
                if (
                    block.width == "half"
                    and isinstance(following, ChartBlock)
                    and following.width == "half"
                    and not _is_table(following)
                ):
                    blocks.pop(0)
                    name = title if not is_used else _joined(block, following, title)
                    yield ChartsSlide(name, (block, following))
                    is_used = True
                else:
                    yield ChartsSlide(block.data.title, (block,), is_named=True)
            case _:
                continue


def _joined(first: ChartBlock, second: ChartBlock, fallback: str) -> str:
    """Dos diapositivas con el mismo título no se distinguen en el índice."""
    a, b = first.data.title, second.data.title
    text = f"{a} y {b[:1].lower()}{b[1:]}"
    return text if text_width(text, 28, DISPLAY) <= BODY else f"{fallback} (gráficos)"


def _sources(document: ReportDocument) -> Iterator[Slide]:
    each = 2 * SOURCE_ROWS
    pages = [document.sources[i : i + each] for i in range(0, len(document.sources), each)]
    notes = tuple(document.notes)
    for index, page in enumerate(pages):
        # Debajo de una lista corta queda sitio para las notas.
        has_room = index == len(pages) - 1 and len(page) <= SOURCE_ROWS
        title = "Fuentes" if index == 0 else "Fuentes (continuación)"
        yield SourcesSlide(title, tuple(page), notes if has_room else ())
        if has_room:
            notes = ()
    if notes:
        yield SourcesSlide("Cómo leer este informe", (), notes)


def plan_slides(document: ReportDocument) -> list[Slide]:
    """Todas menos la portada."""
    slides = [s for section in document.sections() for s in _section(document, section)]
    return [*slides, *_sources(document)]
