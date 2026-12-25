"""Presentación de PowerPoint: textos, tablas y gráficos nativos, para poder retocarla.

Los estilos viven en el patrón de diapositivas, así que lo que añada la persona sale
con el mismo aspecto. El reparto entre diapositivas lo decide slides.py.
"""

from __future__ import annotations

from collections.abc import Sequence
from io import BytesIO
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.oxml.shapes.autoshape import CT_Shape
from pptx.util import Emu, Pt

from app import formatting as fmt
from app.brand import APP_NAME
from app.charts.result import ChartData
from app.charts.spec import ChartType
from app.labels import DIMENSION, HEALTH
from app.reports.blocks import ChartBlock, HealthBlock, KpisBlock, KpiTile
from app.reports.document import ReportDocument, chart_caption, chart_subtitle, tile_change
from app.reports.icons import status_icon
from app.reports.plot import heat_color, is_drawable, sparkline
from app.reports.raster import to_png
from app.reports.render.native import FONT, add_chart, chart_height, color, reference_note
from app.reports.render.slides import (
    BODY,
    BOTTOM,
    CELL,
    GAP,
    HEAD,
    HEIGHT,
    INDENT,
    KPI_BAND,
    LEAD,
    MARGIN,
    NOTE,
    POINT,
    ROW,
    SIDE,
    SOURCE_ROWS,
    TOP,
    WIDTH,
    ChartsSlide,
    Paragraph,
    Slide,
    SourcesSlide,
    StateSlide,
    TableSlide,
    TextSlide,
    line_count,
    measure_cell,
    plan_slides,
)
from app.reports.render.tables import TINTS, TableData, fit_columns, table_data
from app.reports.scene import Scene
from app.reports.theme import LIGHT, STRONG, shorten, text_width
from app.schemas.domain import HealthStatus

_LEVELS = {"lead": 0, "point": 1, "step": 2, "body": 3}
# Lo que sobresale la viñeta de cada nivel.
_HANG = {"point": 14, "step": 18}
_COVER, _TEXT, _TITLE = 0, 1, 2
# Petróleo algo más claro que el fondo de la portada: se intuye, no compite.
_COVER_MARK, _COVER_INK = "#1b6b85", "#cfe3ea"

_THEME = {
    "dk1": "ink",
    "lt1": "surface",
    "dk2": "accent",
    "lt2": "sunken",
    **{f"accent{i + 1}": f"series-{i}" for i in range(6)},
    "hlink": "accent",
    "folHlink": "ink-2",
}


# ── Patrón ──────────────────────────────────────────────────────────────────
def _hex(name: str) -> str:
    return LIGHT.get(name, name)[1:]


def _theme(master: Any) -> None:
    """Los colores de la aplicación pasan a ser los del tema."""
    part = master.part.part_related_by(RT.THEME)
    root = etree.fromstring(part.blob)
    scheme = root.find(f".//{qn('a:clrScheme')}")
    scheme.set("name", APP_NAME)
    for name, token in _THEME.items():
        slot = scheme.find(qn(f"a:{name}"))
        for child in list(slot):
            slot.remove(child)
        etree.SubElement(slot, qn("a:srgbClr")).set("val", _hex(token))
    part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _level(
    number: int, size: float, *, left: float = 0, bullet: str = "", after: float = 6, bold: int = 0
) -> Any:
    """Estilo de un nivel de texto del patrón."""
    mark = (
        f'<a:buClr><a:srgbClr val="{_hex("ink-2")}"/></a:buClr>'
        f'<a:buFont typeface="{FONT}"/><a:buChar char="{bullet}"/>'
        if bullet
        else "<a:buNone/>"
    )
    hang = {"•": 14, "→": 18}.get(bullet, 0)
    return parse_xml(
        f'<a:lvl{number}pPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        f'marL="{Pt(left)}" indent="{-Pt(hang)}" algn="l" defTabSz="914400" rtl="0" '
        'eaLnBrk="1" latinLnBrk="0" hangingPunct="1">'
        '<a:lnSpc><a:spcPct val="98000"/></a:lnSpc>'
        f'<a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="{int(after * 100)}"/>'
        f"</a:spcAft>{mark}"
        f'<a:defRPr sz="{int(size * 100)}" b="{bold}" kern="1200">'
        '<a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/>'
        '<a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr>'
        f"</a:lvl{number}pPr>"
    )


def _styles(master: Any) -> None:
    styles = master._element.find(qn("p:txStyles"))
    title, body = styles.find(qn("p:titleStyle")), styles.find(qn("p:bodyStyle"))
    for group, levels in (
        (title, [_level(1, 28, after=0, bold=1)]),
        (
            body,
            [
                _level(1, LEAD, after=10),
                _level(2, POINT, left=14, bullet="•"),
                _level(3, POINT, left=32, bullet="→"),
                _level(4, POINT),
            ],
        ),
    ):
        for level in levels:
            old = group.find(level.tag)
            if old is None:
                group.append(level)
            else:
                group.replace(old, level)


def _place(shape: Any, x: float, y: float, w: float, h: float) -> None:
    shape.left, shape.top, shape.width, shape.height = (Emu(Pt(v)) for v in (x, y, w, h))


def _frame(shape: Any, anchor: Any = MSO_ANCHOR.TOP) -> Any:
    """Texto sin márgenes propios, que se parte por palabras."""
    frame = shape.text_frame
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.word_wrap, frame.vertical_anchor = True, anchor
    return frame


def _prepare(deck: Any, document: ReportDocument) -> None:
    deck.slide_width, deck.slide_height = Pt(WIDTH), Pt(HEIGHT)
    master = deck.slide_master
    _theme(master)
    _styles(master)
    layouts = {layout.name: layout for layout in deck.slide_layouts}
    kept = [layouts[n] for n in ("Title Slide", "Title and Content", "Title Only")]
    for layout in list(deck.slide_layouts):
        if layout not in kept:
            deck.slide_layouts.remove(layout)
    for holder in (master, *kept):
        # Fecha, pie y número de la plantilla: aquí van en un pie propio.
        extra = (2, 3, 4) if holder is master else (10, 11, 12)
        for shape in list(holder.placeholders):
            if shape.placeholder_format.idx in extra:
                shape._element.getparent().remove(shape._element)
    title, body = master.placeholders
    _place(title, MARGIN, 32, BODY, 48)
    _frame(title, MSO_ANCHOR.MIDDLE)
    _place(body, MARGIN, TOP, BODY, BOTTOM - TOP)
    _frame(body)
    for layout, name in zip(kept, ("Portada", "Título y texto", "Solo título"), strict=True):
        layout._element.find(qn("p:cSld")).set("name", name)
    cover = kept[_COVER]
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = color("accent")
    heading, below = cover.placeholders
    _place(heading, 64, 150, 560, 156)
    _frame(heading, MSO_ANCHOR.BOTTOM)
    _place(below, 64, 322, 560, 60)
    _frame(below)
    for layout in kept[1:]:
        _footer(layout, f"{document.workspace} · {document.title}")


def _footer(layout: Any, text: str) -> None:
    """Pie de las diapositivas, con el número. Está en el diseño: se cambia una vez."""
    tree = layout.shapes._spTree
    y, h = HEIGHT - 32, 16
    for index, (x, w) in enumerate(((MARGIN, BODY - 60), (WIDTH - MARGIN - 50, 50.0))):
        name = ("Pie", "Número")[index]
        box = CT_Shape.new_textbox_sp(90 + index, name, *(Emu(Pt(v)) for v in (x, y, w, h)))
        tree.append(box)
        shape = layout.shapes[-1]
        paragraph = _frame(shape, MSO_ANCHOR.MIDDLE).paragraphs[0]
        if index == 0:
            _run(paragraph, shorten(text, w, 10), 10, "ink-2")
            continue
        paragraph.alignment = PP_ALIGN.RIGHT
        field = parse_xml(
            '<a:fld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum">'
            f'<a:rPr lang="es-ES" sz="1000"><a:solidFill><a:srgbClr val="{_hex("ink-2")}"/>'
            "</a:solidFill></a:rPr><a:t>‹Nº›</a:t></a:fld>"
        )
        paragraph._p.append(field)


# ── Piezas ──────────────────────────────────────────────────────────────────
def _run(
    paragraph: Any,
    text: str,
    size: float | None = None,
    ink: str | None = None,
    *,
    bold: Any = None,
) -> Any:
    run = paragraph.add_run()
    run.text = text
    run._r.get_or_add_rPr().set("lang", "es-ES")
    if size is not None:
        run.font.size = Pt(size)
    if ink is not None:
        run.font.color.rgb = color(ink)
    if bold is not None:
        run.font.bold = bold
    return run


def _box(slide: Any, x: float, y: float, w: float, h: float, anchor: Any = MSO_ANCHOR.TOP) -> Any:
    return _frame(slide.shapes.add_textbox(*(Pt(v) for v in (x, y, w, h))), anchor).paragraphs[0]


def _picture(slide: Any, scene: Scene, x: float, y: float, w: float, h: float, text: str) -> None:
    """Dibujo como imagen. Sin texto es decorativo, porque lo que dice ya está escrito."""
    shape = slide.shapes.add_picture(BytesIO(to_png(scene, 4)), *(Pt(v) for v in (x, y, w, h)))
    properties = shape._element.nvPicPr.cNvPr
    properties.set("descr", text)
    if not text:
        shape.name = "Decorativo"


def _plain(shape: Any) -> Any:
    """Quita el estilo del tema, que añade sombra a cada forma."""
    if (style := shape._element.find(qn("p:style"))) is not None:
        shape._element.remove(style)
    return shape


def _title(slide: Any, text: str) -> None:
    paragraph = slide.shapes.title.text_frame.paragraphs[0]
    # Un apartado con un título largo no se sale: baja de tamaño y usa dos líneas.
    size = next((s for s in (28, 24) if text_width(text, s, STRONG) <= BODY), 19)
    while size == 19 and line_count(text, size, BODY, STRONG) > 2:
        text = shorten(text, text_width(text, size, STRONG) * 0.9, size, STRONG)
    _run(paragraph, text, None if size == 28 else size)


def _cell(
    cell: Any,
    text: str,
    size: float,
    *,
    ink: str = "ink",
    bold: bool = False,
    align: Any = PP_ALIGN.LEFT,
    fill: str | None = None,
) -> Any:
    cell.margin_left = cell.margin_right = Pt(8 if align != PP_ALIGN.CENTER else 3)
    cell.margin_top = cell.margin_bottom = Pt(3)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    if fill is None:
        cell.fill.background()
    else:
        cell.fill.solid()
        cell.fill.fore_color.rgb = color(fill)
    paragraph = cell.text_frame.paragraphs[0]
    paragraph.alignment = align
    cell.text_frame.word_wrap = True
    _run(paragraph, text, size, ink, bold=bold)
    return paragraph


def _border(cell: Any, side: str, ink: str, width: float = 0.75) -> None:
    """Filete de una celda (la biblioteca no los trae). side: lnT, lnB…"""
    properties = cell._tc.get_or_add_tcPr()
    line = parse_xml(
        f'<a:{side} xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        f'w="{Pt(width)}" cap="flat"><a:solidFill><a:srgbClr val="{_hex(ink)}"/></a:solidFill>'
        f'<a:prstDash val="solid"/></a:{side}>'
    )
    # Los bordes van antes que el relleno.
    properties.insert(len(properties.findall("*[@w]")), line)


def _grid(slide: Any, x: float, y: float, widths: Sequence[float], heights: Sequence[float]) -> Any:
    """Tabla nativa sin el estilo de colores que PowerPoint pone por defecto."""
    frame = slide.shapes.add_table(
        len(heights), len(widths), Pt(x), Pt(y), Pt(sum(widths)), Pt(sum(heights))
    )
    table = frame.table
    style = frame._element.find(f".//{qn('a:tableStyleId')}")
    # «Sin estilo, sin cuadrícula».
    style.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
    table.horz_banding = False
    table.first_row = True
    for column, width in zip(table.columns, widths, strict=True):
        column.width = Pt(width)
    for row, height in zip(table.rows, heights, strict=True):
        row.height = Pt(height)
    return table


# ── Tablas ──────────────────────────────────────────────────────────────────
def _head_height(table: TableData, widths: Sequence[float]) -> float:
    lines = max(
        line_count(c.title, HEAD, w - 16, STRONG)
        for c, w in zip(table.columns, widths, strict=True)
    )
    return lines * HEAD * 1.22 + 9


def _row_height(row: Sequence[Any], widths: Sequence[float]) -> float:
    lines = max(line_count(c.text, CELL, w - 16) for c, w in zip(row, widths, strict=True))
    return max(ROW, lines * CELL * 1.22 + 8)


def _data_table(slide: Any, table: TableData, widths: Sequence[float], x: float, y: float) -> None:
    heights = [_head_height(table, widths), *(_row_height(r, widths) for r in table.rows)]
    if spare := max(0.0, BOTTOM - y - sum(heights)):
        # Pocas filas: respiran un poco más.
        extra = min(9.0, spare / len(table.rows))
        heights = [heights[0], *(h + extra for h in heights[1:])]
    grid = _grid(slide, x, y, widths, heights)
    for index, column in enumerate(table.columns):
        align = PP_ALIGN.RIGHT if column.is_number else PP_ALIGN.LEFT
        head = grid.cell(0, index)
        _cell(head, column.title, HEAD, ink="ink-2", bold=True, align=align)
        head.vertical_anchor = MSO_ANCHOR.BOTTOM
        _border(head, "lnB", "axis", 1)
        for number, row in enumerate(table.rows, start=1):
            value = row[index]
            fill = TINTS[value.status] if value.status else None
            cell = grid.cell(number, index)
            _cell(cell, value.text, CELL, align=align, fill=f"#{fill}" if fill else None)
            if value.dot:
                _dot(cell, value.dot)
            _border(cell, "lnB", "grid")


def _dot(cell: Any, tone: str) -> None:
    """Marca de color delante del texto: el color nunca va solo."""
    paragraph = cell.text_frame.paragraphs[0]
    mark = _run(paragraph, "● ", 9, tone)
    paragraph._p.remove(mark._r)
    paragraph._p.insert(1 if paragraph._p.pPr is not None else 0, mark._r)


def _heat_table(slide: Any, data: ChartData, x: float, y: float, w: float, h: float) -> None:
    """Un mapa de calor es una tabla con las celdas teñidas."""
    unit = data.y.unit if data.y and data.y.unit else "count"
    names = max((text_width(s.label, CELL) for s in data.series), default=0)
    corner = f"{data.group.label} ↓" if data.group else ""
    first = min(max(names, text_width(corner, HEAD, STRONG)) + 20, w * 0.36)
    each = min((w - first) / max(len(data.categories), 1), 120)
    across = f"{data.x.label} →" if data.x else ""
    rows = [18.0, 22.0]
    rows += [min(48.0, (h - 40) / max(len(data.series), 1))] * len(data.series)
    grid = _grid(slide, x, y, [first, *([each] * len(data.categories))], rows)
    numbers = [v for s in data.series for v in s.values if v is not None]
    peak = max(numbers, default=0)
    if unit == "count":
        peak = max(peak, 4)
    for column in range(len(data.categories) + 1):
        _cell(grid.cell(0, column), across if column == 1 else "", HEAD, ink="ink-2")
    if len(data.categories) > 1:
        grid.cell(0, 1).merge(grid.cell(0, len(data.categories)))
    _cell(grid.cell(1, 0), corner, HEAD, ink="ink-2")
    small = 11 if each >= 58 else 9
    for column, category in enumerate(data.categories, start=1):
        # Calibri ocupa menos de lo que se mide.
        text = shorten(category.label, (each - 2) / 0.9, small)
        _cell(grid.cell(1, column), text, small, ink="ink-2", align=PP_ALIGN.CENTER)
    for r, series in enumerate(data.series, start=2):
        _cell(grid.cell(r, 0), shorten(series.label, first - 16, CELL), CELL)
        for column, value in enumerate(series.values, start=1):
            fill = heat_color(value, peak) if value else "sunken"
            text = fmt.quantity(value, unit, data.currency) if value else ""
            if text_width(text, small, STRONG) > each - 6:
                text = fmt.compact(value or 0, unit, data.currency)
            cell = grid.cell(r, column)
            ink = f"on-{fill}" if value else "ink-2"
            _cell(cell, text, small, ink=ink, bold=True, align=PP_ALIGN.CENTER, fill=fill)
            for side in ("lnL", "lnR", "lnT", "lnB"):
                _border(cell, side, "surface", 1.5)


# ── Gráficos ────────────────────────────────────────────────────────────────
def _about(document: ReportDocument, block: ChartBlock) -> str:
    parts = [chart_subtitle(block), reference_note(block.data), document.later(block)]
    parts += block.data.notes
    return " · ".join(p.rstrip(".") for p in parts if p)


def _figure(
    slide: Any,
    document: ReportDocument,
    block: ChartBlock,
    box: tuple[float, float, float, float],
    *,
    is_named: bool = False,
) -> None:
    x, y, w, h = box
    bottom = y + h
    if not is_named:
        _run(
            _box(slide, x, y, w, 18), shorten(block.data.title, w, 14, STRONG), 14, "ink", bold=True
        )
        y += 19
    if about := _about(document, block):
        lines = min(2, line_count(about, NOTE, w))
        _run(_box(slide, x, y, w, 14 * lines), shorten(about, w * 1.9, NOTE), NOTE, "ink-2")
        y += 14 * lines + 4
    y += 4
    data = block.data
    if data.type in (ChartType.TABLE, ChartType.LIST):
        table = table_data(data)
        _data_table(slide, table, fit_columns(table, w, measure_cell, 16, icon=0), x, y)
    elif not is_drawable(data):
        _run(_box(slide, x, y + 8, w, 20), "Sin datos para este gráfico.", POINT, "ink-2")
    elif data.type is ChartType.HEATMAP:
        _heat_table(slide, data, x, y, w, bottom - y)
    else:
        frame = add_chart(slide.shapes, data, (x, y, w, chart_height(data, bottom - y)))
        frame._element.nvGraphicFramePr.cNvPr.set("descr", block.caption)
        frame.name = data.title


# ── Diapositivas ────────────────────────────────────────────────────────────
def _paragraph(frame: Any, item: Paragraph, scale: float, *, is_first: bool) -> None:
    paragraph = frame.paragraphs[0] if is_first else frame.add_paragraph()
    paragraph.level = _LEVELS[item.level]
    size = None if scale == 1 else round(item.size * scale)
    if scale != 1:
        paragraph.space_after = Pt((10 if item.level == "lead" else 6) * scale)
        if left := INDENT[item.level] * scale:
            properties = paragraph._p.get_or_add_pPr()
            properties.set("marL", str(Pt(left)))
            properties.set("indent", str(-Pt(_HANG[item.level] * scale)))
    _run(paragraph, item.text, size)
    if item.numbers:
        # Con espacio duro: la llamada no salta sola a la línea siguiente.
        numbers = ", ".join(str(n) for n in item.numbers)
        mark = _run(paragraph, f"{fmt.NBSP}{numbers}", size, "ink-2")
        mark._r.get_or_add_rPr().set("baseline", "30000")
    if item.mark:
        _run(paragraph, f"   {item.mark}", round(NOTE * scale), "ink-2")


def _text_slide(slide: Any, document: ReportDocument, plan: TextSlide) -> None:
    body = slide.placeholders[1]
    top = TOP
    if plan.kpis is not None:
        _tiles(slide, plan.kpis, top, 4, 1)
        top += KPI_BAND
    _place(body, MARGIN, top, plan.width, BOTTOM - top)
    for index, item in enumerate(plan.paragraphs):
        _paragraph(body.text_frame, item, plan.scale, is_first=index == 0)
    x = MARGIN + BODY - SIDE
    space = 22.0
    each = (BOTTOM - TOP - space * (len(plan.side) - 1)) / max(len(plan.side), 1)
    for index, block in enumerate(plan.side):
        _figure(slide, document, block, (x, TOP + index * (each + space), SIDE, each))


def _charts_slide(slide: Any, document: ReportDocument, plan: ChartsSlide) -> None:
    each = (BODY - GAP * (len(plan.charts) - 1)) / len(plan.charts)
    for index, block in enumerate(plan.charts):
        box = (MARGIN + index * (each + GAP), TOP, each, BOTTOM - TOP)
        _figure(slide, document, block, box, is_named=plan.is_named)


def _tile(slide: Any, tile: KpiTile, currency: str, x: float, y: float, w: float, k: float) -> None:
    ends = (Pt(v) for v in (x, y, x + w, y))
    line = _plain(slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *ends))
    line.line.color.rgb, line.line.width = color("axis"), Pt(0.75)
    _run(_box(slide, x, y + 7, w, 15), shorten(tile.name, w, 11.5), 11.5, "ink-2")
    value = fmt.quantity(tile.value, tile.unit, currency)
    size = 26 * k
    while text_width(value, size, STRONG) > w - 24:
        size -= 1
    _run(_box(slide, x, y + 23, w, size * 1.2), value, size, "ink", bold=True)
    if tile.status is not None:
        # Calibri es alrededor de un 12 % más estrecha que la fuente con la que se mide.
        at = x + text_width(value, size, STRONG) * 0.88 + 8
        side = 15 * k
        icon = status_icon(tile.status)
        _picture(slide, icon, at, y + 23 + size * 0.62 - side / 2, side, side, HEALTH[tile.status])
    y += 23 + size * 1.2
    if change := tile_change(tile, currency):
        words = {True: "mejora", False: "empeora", None: ""}[tile.is_improving]
        text = f"{change} en la semana" + (f", {words}" if words else "")
        _run(_box(slide, x, y + 1, w, 15), shorten(text, w, NOTE), NOTE, "ink-2")
    known = [p.value for p in tile.trend]
    if sum(v is not None for v in known) >= 2:
        height = 22 * k
        scene = sparkline(known, w, height, "series-0")
        _picture(slide, scene, x, y + 18, w, height, "")


def _tiles(slide: Any, block: KpisBlock, y: float, columns: int, k: float) -> float:
    """Indicadores en filas. Devuelve dónde acaban."""
    height = 96.0 if k == 1 else 130 * k
    each = (BODY - 24 * (columns - 1)) / columns
    for index, tile in enumerate(block.items):
        row, column = divmod(index, columns)
        at = (MARGIN + column * (each + 24), y + row * (height + 14))
        _tile(slide, tile, block.currency, *at, each, k)
    return y + ((len(block.items) - 1) // columns + 1) * (height + 14) + 6


def _state_slide(slide: Any, plan: StateSlide) -> None:
    y = TOP
    if plan.kpis is not None:
        items, is_alone = plan.kpis.items, plan.health is None
        columns = 4 if len(items) > 4 or not is_alone else max(len(items), 2)
        y = _tiles(slide, plan.kpis, y, columns, 1.4 if is_alone else 1)
    if plan.health is not None:
        _health(slide, plan.health, y, BOTTOM - y)


def _health(slide: Any, block: HealthBlock, y: float, room: float) -> None:
    if len(block.rows) == 1:
        _project_health(slide, block, y, room)
        return
    names = [DIMENSION[c.dimension] for c in block.rows[0].dimensions]
    count = len(names) + 1
    first = min(max(text_width(r.name, CELL, STRONG) for r in block.rows) + 18, 210)
    each = (BODY - first) / count
    row = min(ROW + 7, (room - 26) / len(block.rows))
    grid = _grid(slide, MARGIN, y, [first, *([each] * count)], [24, *([row] * len(block.rows))])
    for index, name in enumerate(["Proyecto", "General", *names]):
        align = PP_ALIGN.CENTER if index else PP_ALIGN.LEFT
        text = shorten(name, each - 6, HEAD, STRONG) if index else name
        _cell(grid.cell(0, index), text, HEAD, ink="ink-2", bold=True, align=align)
    for number, line in enumerate(block.rows, start=1):
        _cell(grid.cell(number, 0), shorten(line.name, first - 16, CELL), CELL, bold=True)
        states = [line.overall, *(c.status for c in line.dimensions)]
        for column, status in enumerate(states, start=1):
            _status(grid.cell(number, column), status, 10.5, bold=column == 1)


def _status(cell: Any, status: HealthStatus, size: float, *, bold: bool = False) -> None:
    """Estado escrito sobre un fondo suave: se lee igual sin distinguir el color."""
    fill = f"#{TINTS[status]}"
    _cell(cell, HEALTH[status], size, bold=bold, align=PP_ALIGN.CENTER, fill=fill)
    for side in ("lnL", "lnR", "lnT", "lnB"):
        _border(cell, side, "surface", 1.5)


def _project_health(slide: Any, block: HealthBlock, y: float, room: float) -> None:
    [line] = block.rows
    states = [("Estado general", line.overall, "")]
    ordered = sorted(line.dimensions, key=lambda c: -c.status.rank)
    states += [(DIMENSION[c.dimension], c.status, c.reason or "") for c in ordered]
    row = min(ROW + 5, (room - 4) / len(states))
    widths = [150.0, 110.0, BODY - 260]
    grid = _grid(slide, MARGIN, y, widths, [row] * len(states))
    grid.first_row = False
    for number, (name, status, why) in enumerate(states):
        is_total = number == 0
        _cell(grid.cell(number, 0), name, CELL, bold=is_total)
        _status(grid.cell(number, 1), status, 11, bold=is_total)
        _cell(grid.cell(number, 2), shorten(why, widths[2] - 20, CELL), CELL)
        for column in (0, 2):
            _border(grid.cell(number, column), "lnB", "axis" if is_total else "grid")


def _table_slide(slide: Any, document: ReportDocument, plan: TableSlide) -> None:
    y = TOP
    if about := _about(document, plan.block):
        _run(_box(slide, MARGIN, y - 10, BODY, 15), shorten(about, BODY, NOTE), NOTE, "ink-2")
        y += 10
    if not plan.table.rows:
        _run(_box(slide, MARGIN, y, BODY, 20), "Nada que mostrar.", POINT, "ink-2")
        return
    _data_table(slide, plan.table, plan.widths, MARGIN, y)


def _sources_slide(slide: Any, plan: SourcesSlide) -> None:
    width = (BODY - GAP) / 2
    rows = SOURCE_ROWS
    if plan.notes and plan.sources:
        rows = max(1, -(-len(plan.sources) // 2))
    y = TOP
    for column in range(2):
        items = plan.sources[column * rows : (column + 1) * rows]
        if not items:
            continue
        paragraph = _box(slide, MARGIN + column * (width + GAP), TOP, width, len(items) * 17.0)
        for index, source in enumerate(items):
            if index:
                paragraph = paragraph._parent.add_paragraph()
            paragraph.space_after = Pt(3.5)
            _run(paragraph, f"{source.number}.  ", NOTE, "ink-2")
            _run(paragraph, shorten(source.text, width - 26, NOTE), NOTE, "ink")
        y = max(y, TOP + len(items) * 17 + 14)
    if not plan.notes:
        return
    size = NOTE if plan.sources else POINT
    paragraph = _box(slide, MARGIN, y, 760, BOTTOM - y)
    for index, note in enumerate(plan.notes):
        if index:
            paragraph = paragraph._parent.add_paragraph()
        paragraph.space_after = Pt(5)
        _run(paragraph, note, size, "ink-2" if plan.sources else "ink")


# ── Portada y notas ─────────────────────────────────────────────────────────
def _cover(deck: Any, document: ReportDocument) -> None:
    slide = deck.slides.add_slide(deck.slide_layouts[_COVER])
    size, x, y = 300.0, WIDTH - 64 - 300, (HEIGHT - 300) / 2
    k = size / 24
    lamp = (x + 9.4 * k, y + 0.8 * k, 5.2 * k, 5.2 * k)
    marks = [slide.shapes.add_shape(MSO_SHAPE.OVAL, *(Pt(v) for v in lamp))]
    for bx, by, bw in ((7.75, 8, 8.5), (4.75, 13.2, 14.5), (1.75, 18.4, 20.5)):
        place = (x + bx * k, y + by * k, bw * k, 3.8 * k)
        bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, *(Pt(v) for v in place))
        bar.adjustments[0] = 0.5
        marks.append(bar)
    for mark in marks:
        mark.fill.solid()
        mark.fill.fore_color.rgb = color(_COVER_MARK)
        mark.line.fill.background()
        _plain(mark).name = "Decorativo"
    _run(_box(slide, 64, 64, 560, 20), document.workspace, 14, "surface", bold=True)
    title = slide.shapes.title.text_frame.paragraphs[0]
    size_of_title = next(
        (s for s in (40, 34, 28) if line_count(document.title, s, 540, STRONG) <= 3), 24
    )
    _run(title, document.title, size_of_title, "surface", bold=True)
    below = slide.placeholders[1].text_frame.paragraphs[0]
    below.alignment = PP_ALIGN.LEFT
    _run(below, " · ".join(document.facts), 16, _COVER_INK)
    at = 64.0
    for text in document.marks:
        w = text_width(text, 12, STRONG) + 24
        chip = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, *(Pt(v) for v in (at, HEIGHT - 90, w, 26))
        )
        chip.adjustments[0] = 0.5
        chip.fill.background()
        chip.line.color.rgb, chip.line.width = color(_COVER_INK), Pt(1)
        _plain(chip)
        paragraph = _frame(chip, MSO_ANCHOR.MIDDLE).paragraphs[0]
        paragraph.alignment = PP_ALIGN.CENTER
        _run(paragraph, text, 12, "surface", bold=True)
        at += w + 10


def _notes(slide: Any, document: ReportDocument, plan: Slide) -> None:
    """Notas del orador: qué se ve en cada gráfico y de dónde sale lo que se afirma."""
    lines: list[str] = []
    charts: Sequence[ChartBlock] = ()
    numbers: list[int] = []
    match plan:
        case TextSlide():
            charts = plan.side
            numbers = sorted({n for p in plan.paragraphs for n in p.numbers})
        case ChartsSlide():
            charts = plan.charts
        case _:
            pass
    for block in charts:
        lines.append(f"{block.data.title}. {chart_caption(block)}")
    known = {s.number: s for s in document.sources}
    if numbers:
        lines.append("Fuentes:")
        lines += [f"{n}. {known[n].text}" for n in numbers if n in known]
    if lines:
        slide.notes_slide.notes_text_frame.text = "\n".join(lines)


def render(document: ReportDocument) -> bytes:
    deck = Presentation()
    _prepare(deck, document)
    _cover(deck, document)
    for plan in plan_slides(document):
        layout = _TEXT if isinstance(plan, TextSlide) else _TITLE
        slide = deck.slides.add_slide(deck.slide_layouts[layout])
        _title(slide, plan.title)
        match plan:
            case TextSlide():
                _text_slide(slide, document, plan)
            case ChartsSlide():
                _charts_slide(slide, document, plan)
            case StateSlide():
                _state_slide(slide, plan)
            case TableSlide():
                _table_slide(slide, document, plan)
            case SourcesSlide():
                _sources_slide(slide, plan)
        _notes(slide, document, plan)
    about = deck.core_properties
    about.title, about.subject = document.title, document.dated
    about.author = document.author or document.workspace
    about.language, about.keywords = "es-ES", ""
    target = BytesIO()
    deck.save(target)
    return target.getvalue()
