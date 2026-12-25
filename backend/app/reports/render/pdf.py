"""Informe en PDF, en A4 y con los gráficos como dibujo vectorial."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape
from io import BytesIO
from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfdoc import PDFString
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BalancedColumns,
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app import formatting as fmt
from app.brand import APP_NAME
from app.charts.spec import ChartType
from app.labels import DIMENSION, HEALTH
from app.reports.blocks import (
    Block,
    ChartBlock,
    HealthBlock,
    KpisBlock,
    KpiTile,
    StatementsBlock,
    TextBlock,
)
from app.reports.document import (
    ReportDocument,
    Section,
    chart_subtitle,
    digest,
    tag,
    tile_change,
)
from app.reports.icons import arrow, brand_mark, status_icon
from app.reports.plot import FULL, HALF, is_drawable, plot, sparkline
from app.reports.render.tables import fit_columns, legend_statuses, table_data
from app.reports.scene import Area, Box, Dot, Item, Label, Line, Scene
from app.reports.theme import (
    DISPLAY,
    FIGURES,
    LIGHT,
    STRONG,
    TEXT,
    load_fonts,
    shorten,
    text_width,
)
from app.schemas.domain import HealthStatus

_WIDTH, _HEIGHT = A4
_MARGIN = 48.0
_BODY = _WIDTH - 2 * _MARGIN
_SCALE = _BODY / FULL
_GUTTER = (FULL - 2 * HALF) * _SCALE
_HALF = HALF * _SCALE

# Hasta estas filas, una tabla no se parte entre dos páginas.
_WHOLE_TABLE = 14

_INK, _INK_2 = LIGHT["ink"], LIGHT["ink-2"]


def _style(name: str, size: float, leading: float, face: str = TEXT, **more: Any) -> ParagraphStyle:
    return ParagraphStyle(
        name,
        fontName=face,
        fontSize=size,
        leading=leading,
        bulletFontName=face,
        bulletFontSize=size,
        textColor=HexColor(more.pop("color", _INK)),
        **more,
    )


_TITLE = _style("title", 24, 28, DISPLAY)
_FACTS = _style("facts", 9, 13, color=_INK_2)
_HEADING = _style(
    "heading",
    14.5,
    18,
    DISPLAY,
    color=LIGHT["accent"],
    spaceBefore=20,
    spaceAfter=7,
    keepWithNext=1,
)
_LEAD = _style("lead", 12, 17.5, spaceAfter=7)
_BODY_TEXT = _style("body", 9.5, 14, spaceAfter=5)
_ITEM = _style("item", 9.5, 14, leftIndent=11, bulletIndent=1, spaceAfter=4)
_STEP = _style("step", 9.5, 14, leftIndent=24, bulletIndent=11, spaceAfter=4)
_CHART_TITLE = _style("chart", 9.5, 13, STRONG, keepWithNext=1)
_SMALL = _style("small", 7.8, 11, color=_INK_2)
_CELL = _style("cell", 8.4, 11)
_CELL_NUMBER = _style("cell-number", 8.4, 11, FIGURES, alignment=TA_RIGHT)
_HEAD = _style("head", 7.6, 10, STRONG, color=_INK_2)
_HEAD_NUMBER = _style("head-number", 7.6, 10, STRONG, color=_INK_2, alignment=TA_RIGHT)


# ── Dibujo ──────────────────────────────────────────────────────────────────
def _color(name: str) -> HexColor:
    return HexColor(LIGHT.get(name, name))


def _paint(canvas: Canvas, item: Item, height: float, k: float) -> None:
    match item:
        case Box():
            canvas.setFillColor(_color(item.fill))
            _rounded(canvas, item, height, k)
        case Line():
            path = canvas.beginPath()
            path.moveTo(item.points[0][0] * k, height - item.points[0][1] * k)
            for x, y in item.points[1:]:
                path.lineTo(x * k, height - y * k)
            canvas.setStrokeColor(_color(item.stroke))
            canvas.setLineWidth(item.width * k)
            canvas.setLineJoin(1)
            canvas.setLineCap(0 if item.dash or item.width <= 1 else 1)
            canvas.setDash([d * k for d in item.dash] if item.dash else [])
            canvas.drawPath(path, stroke=1, fill=0)
        case Area():
            path = canvas.beginPath()
            path.moveTo(item.points[0][0] * k, height - item.points[0][1] * k)
            for x, y in item.points[1:]:
                path.lineTo(x * k, height - y * k)
            path.close()
            canvas.setFillColor(_color(item.fill))
            canvas.setFillAlpha(item.opacity)
            canvas.drawPath(path, stroke=0, fill=1)
            canvas.setFillAlpha(1)
        case Dot():
            x, y = item.x * k, height - item.y * k
            if item.ring:
                canvas.setFillColor(_color("surface"))
                canvas.circle(x, y, (item.r + item.ring) * k, stroke=0, fill=1)
            canvas.setFillColor(_color(item.fill))
            canvas.circle(x, y, item.r * k, stroke=0, fill=1)
        case Label():
            canvas.setFillColor(_color(item.fill))
            canvas.setFont(item.face, item.size * k)
            draw = {
                "start": canvas.drawString,
                "middle": canvas.drawCentredString,
                "end": canvas.drawRightString,
            }[item.anchor]
            draw(item.x * k, height - item.y * k, item.text)


def _rounded(canvas: Canvas, box: Box, height: float, k: float) -> None:
    left, right = box.x * k, (box.x + box.w) * k
    top, bottom = height - box.y * k, height - (box.y + box.h) * k
    radius = min(box.radius * k, (right - left) / 2 if all(box.corners) else right - left)
    tl, tr, br, bl = (radius if on else 0.0 for on in box.corners)
    # Un cuarto de círculo con una curva de Bézier.
    c = 0.5523
    path = canvas.beginPath()
    path.moveTo(left + tl, top)
    path.lineTo(right - tr, top)
    if tr:
        path.curveTo(right - tr + tr * c, top, right, top - tr + tr * c, right, top - tr)
    path.lineTo(right, bottom + br)
    if br:
        path.curveTo(right, bottom + br - br * c, right - br + br * c, bottom, right - br, bottom)
    path.lineTo(left + bl, bottom)
    if bl:
        path.curveTo(left + bl - bl * c, bottom, left, bottom + bl - bl * c, left, bottom + bl)
    path.lineTo(left, top - tl)
    if tl:
        path.curveTo(left, top - tl + tl * c, left + tl - tl * c, top, left + tl, top)
    path.close()
    canvas.drawPath(path, stroke=0, fill=1)


def paint(canvas: Canvas, scene: Scene, x: float, y: float, scale: float = 1) -> None:
    """Dibuja con la esquina inferior izquierda en (x, y)."""
    canvas.saveState()
    canvas.translate(x, y)
    for item in scene.items:
        _paint(canvas, item, scene.height * scale, scale)
    canvas.restoreState()


class _Drawing(Flowable):
    def __init__(self, scene: Scene, scale: float = 1, *, drop: float = 0) -> None:
        super().__init__()
        self._scene, self._scale, self._drop = scene, scale, drop

    def wrap(self, *_: float) -> tuple[float, float]:
        return self._scene.width * self._scale, self._scene.height * self._scale

    def draw(self) -> None:
        paint(self.canv, self._scene, 0, -self._drop, self._scale)


# ── Piezas ──────────────────────────────────────────────────────────────────
def _quiet(text: str) -> str:
    return f'<font size="7.6" color="{_INK_2}">{escape(text)}</font>'


def _references(numbers: Sequence[int]) -> str:
    if not numbers:
        return ""
    links = ", ".join(f'<a href="#fuente-{n}" color="{_INK_2}">{n}</a>' for n in numbers)
    return f'<super size="6.6" rise="3.4"><font color="{_INK_2}">{links}</font></super>'


def _statements(document: ReportDocument, block: StatementsBlock, *, is_first: bool) -> list[Any]:
    story: list[Any] = []
    for index, item in enumerate(block.items):
        mark = tag(item)
        text = escape(item.text) + _references(document.cited(block, item))
        if mark:
            # Espacio duro: la marca no se queda sola en una línea.
            text += _quiet(f"\u00a0 {mark}" if " " in mark else f"\u00a0\u00a0{mark}")
        if index == 0:
            story.append(Paragraph(text, _LEAD if is_first else _BODY_TEXT))
        elif document.is_next_step(block, index):
            story.append(Paragraph(text, _STEP, bulletText="→"))
        else:
            story.append(Paragraph(text, _ITEM, bulletText="•"))
    if (later := document.later(block)) and story:
        story.append(Paragraph(later, _SMALL))
    story.append(Spacer(0, 5))
    return story


class _Value(Flowable):
    """Cifra grande con su estado al lado."""

    def __init__(self, text: str, status: HealthStatus | None, width: float) -> None:
        super().__init__()
        self._size = 19.0
        while text_width(text, self._size, DISPLAY) > width - 18 and self._size > 11:
            self._size -= 1
        self._text, self._status, self._width = text, status, width

    def wrap(self, *_: float) -> tuple[float, float]:
        return self._width, 24

    def draw(self) -> None:
        canvas = self.canv
        canvas.setFillColor(_color("ink"))
        canvas.setFont(DISPLAY, self._size)
        canvas.drawString(0, 5, self._text)
        if self._status is not None:
            x = text_width(self._text, self._size, DISPLAY) + 6
            paint(canvas, status_icon(self._status, 11), x, 6.5)


def _tile(tile: KpiTile, currency: str, width: float) -> list[Any]:
    parts: list[Any] = [
        Paragraph(escape(tile.name), _SMALL),
        _Value(fmt.quantity(tile.value, tile.unit, currency), tile.status, width),
    ]
    change = tile_change(tile, currency)
    if change is None:
        parts.append(
            Paragraph("Sin cambios en la semana" if tile.delta is not None else "", _SMALL)
        )
    else:
        effect = {True: ", mejora", False: ", empeora", None: ""}[tile.is_improving]
        color = {True: "good", False: "critical", None: "ink-2"}[tile.is_improving]
        icon = _Drawing(arrow((tile.delta or 0) > 0, color, 6), drop=1.5)
        row = Table([[icon, Paragraph(f"{escape(change)}{effect}", _SMALL)]], [9, width - 9])
        row.setStyle(_tight())
        parts.append(row)
    if sum(1 for p in tile.trend if p.value is not None) > 1:
        line = sparkline([p.value for p in tile.trend], width / _SCALE, 34, "series-0")
        parts += [Spacer(0, 3), _Drawing(line, _SCALE)]
    return parts


def _tight(*extra: Any) -> TableStyle:
    return TableStyle(
        [
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            *extra,
        ]
    )


def _kpis(block: KpisBlock) -> list[Any]:
    gap = 14.0
    columns = 4 if len(block.items) != 3 else 3
    width = (_BODY - gap * (columns - 1)) / columns
    story: list[Any] = []
    for start in range(0, len(block.items), columns):
        tiles = block.items[start : start + columns]
        cells: list[Any] = []
        widths: list[float] = []
        style: list[Any] = [("TOPPADDING", (0, 0), (-1, -1), 6)]
        for index, tile in enumerate(tiles):
            if index:
                cells.append("")
                widths.append(gap)
            style.append(("LINEABOVE", (index * 2, 0), (index * 2, 0), 0.75, _color("axis")))
            cells.append(_tile(tile, block.currency, width))
            widths.append(width)
        table = Table([cells], widths, hAlign="LEFT")
        table.setStyle(_tight(*style))
        story += [table, Spacer(0, 12)]
    return story


def _health(block: HealthBlock, *, is_portfolio: bool) -> list[Any]:
    if len(block.rows) == 1 and not is_portfolio:
        return _project_health(block)
    return _portfolio_health(block)


def _project_health(block: HealthBlock) -> list[Any]:
    [row] = block.rows
    summary = digest(row)
    icon = 11.0
    lines: list[list[Any]] = [
        [
            _Drawing(status_icon(row.overall, icon)),
            Paragraph(f'<font name="{STRONG}">Estado general</font>', _BODY_TEXT),
            Paragraph(f'<font name="{STRONG}">{HEALTH[row.overall]}</font>', _BODY_TEXT),
        ]
    ]
    for name, status, reason in summary.problems:
        lines.append(
            [
                _Drawing(status_icon(status, icon)),
                Paragraph(name, _BODY_TEXT),
                Paragraph(f"{HEALTH[status]}. {escape(reason)}", _BODY_TEXT),
            ]
        )
    for status, names in (
        (HealthStatus.GREEN, summary.good),
        (HealthStatus.UNKNOWN, summary.unknown),
    ):
        if names:
            lines.append(
                [
                    _Drawing(status_icon(status, icon)),
                    Paragraph(HEALTH[status], _BODY_TEXT),
                    Paragraph(", ".join(names), _BODY_TEXT),
                ]
            )
    table = Table(lines, [18, 92, _BODY - 110], hAlign="LEFT")
    table.setStyle(
        _tight(
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, -1), (-1, -1), 1.5),
            ("LINEABOVE", (0, 0), (-1, 0), 0.75, _color("axis")),
            ("LINEABOVE", (0, 1), (-1, -1), 0.5, _color("grid")),
            ("LINEBELOW", (0, -1), (-1, -1), 0.75, _color("axis")),
        )
    )
    return [KeepTogether([table]), Spacer(0, 14)]


def _portfolio_health(block: HealthBlock) -> list[Any]:
    if not block.rows:
        return []
    centered = _style("c", 7.6, 10, STRONG, color=_INK_2, alignment=1)
    dimensions = [c.dimension for c in block.rows[0].dimensions]
    icon = 10.5
    each = 47.0
    name_width = _BODY - each * (len(dimensions) + 1)
    head = [
        Paragraph("Proyecto", _HEAD),
        Paragraph("General", centered),
        *(Paragraph(DIMENSION[d].replace("Dependencias", "Depend."), centered) for d in dimensions),
    ]
    rows = [
        [
            Paragraph(f'<font name="{STRONG}">{escape(row.name)}</font>', _CELL),
            _Drawing(status_icon(row.overall, icon)),
            *(_Drawing(status_icon(cell.status, icon)) for cell in row.dimensions),
        ]
        for row in block.rows
    ]
    table = Table([head, *rows], [name_width, *([each] * (len(dimensions) + 1))], repeatRows=1)
    table.setStyle(
        _tight(
            ("TOPPADDING", (0, 0), (-1, -1), 4.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 0), (-1, -1), "CENTER"),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, _color("axis")),
            ("LINEBELOW", (0, 1), (-1, -1), 0.5, _color("grid")),
        )
    )
    used = legend_statuses(
        [s for r in block.rows for s in (r.overall, *(c.status for c in r.dimensions))]
    )
    return [table, Spacer(0, 6), _Drawing(_legend(used)), Spacer(0, 14)]


def _legend(statuses: Sequence[HealthStatus]) -> Scene:
    scene = Scene(_BODY, 9)
    x = 0.0
    for status in statuses:
        scene.place(status_icon(status, 8), x, 0.5)
        scene.add(Label(x + 12, 7.4, HEALTH[status], 7.8))
        x += 12 + text_width(HEALTH[status], 7.8) + 14
    return scene


# ── Gráficos y tablas ───────────────────────────────────────────────────────
def _chart_head(document: ReportDocument, block: ChartBlock, *, is_named: bool) -> list[Any]:
    notes = [n for n in (chart_subtitle(block), document.later(block)) if n]
    head: list[Any] = [] if is_named else [Paragraph(escape(block.data.title), _CHART_TITLE)]
    if notes:
        head.append(Paragraph(escape(" · ".join(notes)), _SMALL))
    head.append(Spacer(0, 5))
    return head


def _chart(
    document: ReportDocument, block: ChartBlock, width: float, *, is_named: bool = False
) -> list[Any]:
    parts = _chart_head(document, block, is_named=is_named)
    if is_drawable(block.data):
        parts.append(_Drawing(plot(block.data, width), _SCALE))
    else:
        parts.append(Paragraph("Sin datos para este gráfico.", _SMALL))
    if block.data.notes:
        parts += [Spacer(0, 3), Paragraph(escape(" ".join(block.data.notes)), _SMALL)]
    return parts


def _pair(document: ReportDocument, left: ChartBlock, right: ChartBlock) -> list[Any]:
    table = Table(
        [[_chart(document, left, HALF), "", _chart(document, right, HALF)]],
        [_HALF, _GUTTER, _HALF],
    )
    table.setStyle(_tight())
    return [table, Spacer(0, 16)]


def _table(document: ReportDocument, block: ChartBlock, *, is_named: bool) -> list[Any]:
    data = table_data(block.data)
    head = _chart_head(document, block, is_named=is_named)
    if not data.rows:
        return [KeepTogether([*head, Paragraph("No hay nada que listar.", _SMALL)]), Spacer(0, 14)]
    icon = 11.0

    def measure(text: str, is_title: bool) -> float:
        return text_width(text, 7.6 if is_title else 8.4, STRONG if is_title else FIGURES)

    widths = fit_columns(data, _BODY, measure, 10, icon=icon)
    lines: list[list[Any]] = [
        [Paragraph(escape(c.title), _HEAD_NUMBER if c.is_number else _HEAD) for c in data.columns]
    ]
    for row in data.rows:
        line: list[Any] = []
        for cell, column, width in zip(row, data.columns, widths, strict=True):
            body = Paragraph(escape(cell.text), _CELL_NUMBER if column.is_number else _CELL)
            if cell.status is None and cell.dot is None:
                line.append(body)
                continue
            mark = (
                _Drawing(status_icon(cell.status, 8), drop=0.5)
                if cell.status
                else _Drawing(Scene(8, 8, [Dot(4, 4, 3.2, cell.dot or "muted")]), drop=0.5)
            )
            inner = Table([[mark, body]], [icon, width - icon - 10])
            inner.setStyle(_tight())
            line.append(inner)
        lines.append(line)
    table = Table(lines, widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.75, _color("axis")),
                ("LINEBELOW", (0, 1), (-1, -1), 0.5, _color("grid")),
                # Al cambiar de página no quedan una o dos filas sueltas.
                ("NOSPLIT", (0, 0), (-1, min(3, len(data.rows)))),
                ("NOSPLIT", (0, max(-3, -len(data.rows))), (-1, -1)),
            ]
        )
    )
    story: list[Any] = [*head, table]
    if block.data.notes:
        story += [Spacer(0, 4), Paragraph(escape(" ".join(block.data.notes)), _SMALL)]
    if len(data.rows) <= _WHOLE_TABLE:
        return [KeepTogether(story), Spacer(0, 16)]
    return [CondPageBreak(110), *story, Spacer(0, 16)]


def _is_table(block: Block) -> bool:
    return isinstance(block, ChartBlock) and block.data.type in (ChartType.TABLE, ChartType.LIST)


def _is_half(block: Block | None) -> bool:
    return isinstance(block, ChartBlock) and block.width == "half" and not _is_table(block)


def _section(document: ReportDocument, section: Section, *, is_first: bool) -> list[Any]:
    story: list[Any] = []
    blocks = section.blocks
    index = 0
    lead = is_first
    while index < len(blocks):
        block = blocks[index]
        following = blocks[index + 1] if index + 1 < len(blocks) else None
        index += 1
        match block:
            case StatementsBlock():
                story += _statements(document, block, is_first=lead)
                lead = False
            case TextBlock():
                for paragraph in block.text.split("\n"):
                    if paragraph.strip():
                        story.append(Paragraph(escape(paragraph), _BODY_TEXT))
                story.append(Spacer(0, 5))
            case KpisBlock():
                story += _kpis(block)
            case HealthBlock():
                story += _health(block, is_portfolio=document.is_portfolio)
            case ChartBlock() if _is_table(block):
                story += _table(document, block, is_named=section.names(block))
            case ChartBlock():
                if _is_half(block) and isinstance(following, ChartBlock) and _is_half(following):
                    story += _pair(document, block, following)
                    index += 1
                else:
                    chart = _chart(document, block, FULL, is_named=section.names(block))
                    story += [KeepTogether(chart), Spacer(0, 16)]
            case _:
                continue
    return story


class _Heading(Paragraph):
    """Título que además aparece en el índice lateral del lector de PDF."""

    def __init__(self, text: str, key: str) -> None:
        super().__init__(escape(text), _HEADING)
        self._entry, self._key = text, key

    def draw(self) -> None:
        self.canv.bookmarkPage(self._key)
        self.canv.addOutlineEntry(self._entry, self._key, 0)
        super().draw()


def _headed(heading: _Heading, content: list[Any]) -> list[Any]:
    """Une el título con lo que le sigue: nunca se queda solo al pie de una página."""
    match content:
        case [KeepTogether() as whole, *rest]:
            return [KeepTogether([heading, *whole._content]), *rest]
        case [CondPageBreak(), *rest]:
            return [CondPageBreak(150), heading, *rest]
        case _:
            return [heading, *content]


# ── Páginas ─────────────────────────────────────────────────────────────────
class _Numbered(Canvas):
    """Escribe el pie al final, cuando ya se sabe cuántas páginas hay."""

    footer = ""
    title = ""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._pages: list[dict[str, Any]] = []

    def showPage(self) -> None:  # noqa: N802 - nombre de reportlab
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._pages)
        for number, page in enumerate(self._pages, start=1):
            self.__dict__.update(page)
            self._chrome(number, total)
            super().showPage()
        super().save()

    def _chrome(self, number: int, total: int) -> None:
        self.setFillColor(_color("ink-2"))
        self.setFont(TEXT, 7.8)
        if number > 1:
            self.drawString(_MARGIN, _HEIGHT - 32, shorten(self.title, _BODY, 7.8))
        paint(self, brand_mark(9, "ink-2"), _MARGIN, 26.5)
        self.drawString(_MARGIN + 13, 28, self.footer)
        self.drawRightString(_WIDTH - _MARGIN, 28, f"{number} de {total}")


def _masthead(document: ReportDocument) -> list[Any]:
    story: list[Any] = [Paragraph(escape(document.workspace), _style("ws", 9, 12, STRONG))]
    story += [Spacer(0, 14), Paragraph(escape(document.title), _TITLE), Spacer(0, 5)]
    story.append(Paragraph(escape(" · ".join(document.facts)), _FACTS))
    if document.marks:
        scene = Scene(_BODY, 15)
        x = 0.0
        for mark in document.marks:
            w = text_width(mark, 7.8, STRONG) + 14
            scene.add(Box(x, 0, w, 15, "sunken", 7.5))
            scene.add(Label(x + 7, 10.3, mark, 7.8, "ink", face=STRONG))
            x += w + 5
        story += [Spacer(0, 7), _Drawing(scene)]
    return [*story, Spacer(0, 18)]


def _closing(document: ReportDocument) -> list[Any]:
    story: list[Any] = []
    if document.sources:
        story.append(_Heading("Fuentes", "fuentes"))
        entry = _style("source", 7.8, 10.5, color=_INK_2, leftIndent=15, spaceAfter=2.5)
        entries = [
            Paragraph(
                f'<a name="fuente-{s.number}"/>{escape(s.text)}', entry, bulletText=f"{s.number}"
            )
            for s in document.sources
        ]
        story.append(BalancedColumns(entries, nCols=2, needed=60, innerPadding=16, endSlack=0.2))
        story.append(Spacer(0, 12))
    notes = [
        Paragraph(escape(n), _style("n", 7.8, 11, color=_INK_2, spaceAfter=3))
        for n in document.notes
    ]
    return [*story, KeepTogether(notes)]


def render(document: ReportDocument) -> bytes:
    load_fonts()
    story = _masthead(document)
    for index, section in enumerate(document.sections()):
        content = _section(document, section, is_first=index == 0)
        if section.heading:
            content = _headed(_Heading(section.heading, f"apartado-{index}"), content)
        story += content
    story += _closing(document)

    class Pages(_Numbered):
        title = document.title
        footer = f"Hecho con {APP_NAME} · {document.dated}"

    target = BytesIO()
    template = BaseDocTemplate(
        target,
        pagesize=A4,
        title=document.title,
        author=document.author or document.workspace,
        subject=document.dated,
        creator=APP_NAME,
        lang="es-ES",
    )
    frame = {"leftPadding": 0, "rightPadding": 0, "topPadding": 0, "bottomPadding": 0}
    first = Frame(_MARGIN, 54, _BODY, _HEIGHT - 54 - 44, id="first", **frame)
    rest = Frame(_MARGIN, 54, _BODY, _HEIGHT - 54 - 56, id="rest", **frame)

    def prepare(canvas: Canvas, _: Any) -> None:
        canvas._doc.Catalog.Lang = PDFString("es-ES")

    template.addPageTemplates(
        [
            PageTemplate("first", [first], onPage=prepare, autoNextPageTemplate="rest"),
            PageTemplate("rest", [rest]),
        ]
    )
    template.build(story, canvasmaker=Pages)
    return target.getvalue()
