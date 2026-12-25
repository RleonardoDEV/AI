"""Informe en Word, con estilos y tablas nativos: se puede retocar como cualquier otro."""

from __future__ import annotations

from collections.abc import Sequence
from io import BytesIO
from typing import Any

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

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
    chart_caption,
    chart_subtitle,
    digest,
    tag,
    tile_change,
)
from app.reports.icons import status_icon
from app.reports.plot import FULL, HALF, is_drawable, plot, sparkline
from app.reports.raster import to_png
from app.reports.render.tables import fit_columns, legend_statuses, table_data
from app.reports.scene import Scene
from app.reports.theme import LIGHT, STRONG, TEXT, rgb, text_width
from app.schemas.domain import HealthStatus

_FONT = "Calibri"
_MARGIN = Mm(20)
# Ancho útil de un A4 con esos márgenes, en puntos.
_BODY = 481.9
_GAP = 14.0
# Hasta estas filas, una tabla no se parte entre dos páginas.
_WHOLE_TABLE = 14

_LEAD, _STEP, _CHART, _NOTE, _CELL, _HEAD, _FIGURE = (
    "Entradilla",
    "Siguiente paso",
    "Título de gráfico",
    "Nota",
    "Celda",
    "Cabecera de tabla",
    "Cifra",
)


# ── Estilos ─────────────────────────────────────────────────────────────────
def _color(name: str) -> RGBColor:
    return RGBColor(*rgb(LIGHT.get(name, name)))


def _set_font(style: Any, size: float, *, bold: bool = False, color: str = "ink") -> None:
    font = style.font
    font.name, font.size, font.bold, font.italic = _FONT, Pt(size), bold, False
    font.color.rgb = _color(color)
    fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
    for kind in ("ascii", "hAnsi", "cs", "eastAsia"):
        # La fuente del tema de la plantilla mandaría sobre la elegida.
        fonts.attrib.pop(qn(f"w:{kind}Theme"), None)
        fonts.set(qn(f"w:{kind}"), _FONT)


def _spacing(style: Any, before: float, after: float, line: float = 1.12) -> None:
    layout = style.paragraph_format
    layout.space_before, layout.space_after, layout.line_spacing = Pt(before), Pt(after), line


def _prepare_styles(word: Any) -> None:
    styles = word.styles
    defaults = styles.element.find(qn("w:docDefaults")).find(qn("w:rPrDefault"))
    language = defaults.find(qn("w:rPr")).find(qn("w:lang"))
    for kind in ("val", "eastAsia"):
        language.set(qn(f"w:{kind}"), "es-ES")

    _set_font(styles["Normal"], 10.5)
    _spacing(styles["Normal"], 0, 5)
    title = styles["Title"]
    _set_font(title, 25, bold=True)
    _spacing(title, 0, 3, 1.0)
    if (border := title.element.pPr.find(qn("w:pBdr"))) is not None:
        title.element.pPr.remove(border)
    heading = styles["Heading 1"]
    _set_font(heading, 15, bold=True, color="accent")
    _spacing(heading, 18, 6, 1.0)
    bullet = styles["List Bullet"]
    _set_font(bullet, 10.5)
    _spacing(bullet, 0, 4)
    if (merged := bullet.element.pPr.find(qn("w:contextualSpacing"))) is not None:
        bullet.element.pPr.remove(merged)

    for name, size, bold, color, before, after in (
        (_LEAD, 13, False, "ink", 0, 6),
        (_STEP, 10.5, False, "ink", 0, 4),
        (_CHART, 10.5, True, "ink", 4, 1),
        (_NOTE, 8.5, False, "ink-2", 0, 3),
        (_CELL, 9.5, False, "ink", 2.5, 2.5),
        (_HEAD, 8.5, True, "ink-2", 2.5, 2.5),
        (_FIGURE, 19, True, "ink", 0, 0),
    ):
        style = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = styles["Normal"]
        _set_font(style, size, bold=bold, color=color)
        _spacing(style, before, after, 1.0 if name in (_CELL, _HEAD, _FIGURE) else 1.12)
    styles[_CHART].paragraph_format.keep_with_next = True
    step = styles[_STEP].paragraph_format
    step.left_indent, step.first_line_indent = Pt(32), Pt(-14)
    step.tab_stops.add_tab_stop(Pt(32))


# ── Piezas de Word que la biblioteca no trae ────────────────────────────────
def _element(name: str, /, **attributes: str) -> Any:
    element = OxmlElement(f"w:{name}")
    for key, value in attributes.items():
        element.set(qn(f"w:{key}"), value)
    return element


# Orden que fija el esquema. Word puede dar por dañado un documento que no lo respeta.
_ORDER = {
    "tblPr": (
        *("tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize"),
        *("tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd"),
        *("tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription"),
    ),
    "tcPr": (
        *("cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap"),
        *("tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"),
    ),
    "tcBorders": ("top", "left", "bottom", "right", "insideH", "insideV"),
}


def _put(parent: Any, child: Any) -> None:
    """Añade un elemento en el sitio que le toca."""
    order = [qn(f"w:{name}") for name in _ORDER[parent.tag.rpartition("}")[2]]]
    place = order.index(child.tag)
    for sibling in parent:
        if sibling.tag in order and order.index(sibling.tag) > place:
            sibling.addprevious(child)
            return
    parent.append(child)


def _reference(paragraph: Any, numbers: Sequence[int]) -> None:
    """Llamadas a las fuentes, en superíndice y con enlace a cada una."""
    for index, number in enumerate(numbers):
        link = _element("hyperlink", anchor=f"fuente_{number}")
        run = paragraph.add_run(f"{', ' if index else ''}{number}")
        run.font.superscript = True
        run.font.color.rgb = _color("ink-2")
        link.append(run._r)
        paragraph._p.append(link)


def _bookmark(paragraph: Any, number: int) -> None:
    start = _element("bookmarkStart", id=str(number), name=f"fuente_{number}")
    paragraph._p.insert(1 if paragraph._p.pPr is not None else 0, start)
    paragraph._p.append(_element("bookmarkEnd", id=str(number)))


def _field(paragraph: Any, code: str) -> None:
    field = _element("fldSimple", instr=code)
    run = paragraph.add_run("1")
    field.append(run._r)
    paragraph._p.append(field)


_DECORATIVE = "http://schemas.microsoft.com/office/drawing/2017/decorative"
_DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _picture(paragraph: Any, scene: Scene, width: float, text: str) -> None:
    """Inserta un dibujo. Sin texto alternativo, se declara decorativo."""
    run = paragraph.add_run()
    # Los iconos son diminutos: con más densidad se ven limpios al ampliar.
    image = to_png(scene, 6 if scene.width < 40 else 2.5)
    run.add_picture(BytesIO(image), width=Pt(width))
    [inline] = run._r.xpath(".//wp:inline")
    for side in ("distT", "distB", "distL", "distR"):
        # Sin declararlo, cada programa añade su propio margen.
        inline.set(side, "0")
    [details] = run._r.xpath(".//wp:docPr")
    details.set("descr", text)
    if not text:
        extensions = details.makeelement(f"{{{_DRAWING}}}extLst")
        extension = extensions.makeelement(
            f"{{{_DRAWING}}}ext", {"uri": "{C183D7F6-B498-43B3-948B-1728B52AA6E4}"}
        )
        extension.append(extension.makeelement(f"{{{_DECORATIVE}}}decorative", {"val": "1"}))
        extensions.append(extension)
        details.append(extensions)


def _table(parent: Any, rows: int, widths: Sequence[float], *, padding: float = 0) -> Any:
    """Tabla sin bordes ni márgenes, con anchos fijos."""
    table = parent.add_table(rows=rows, cols=len(widths))
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    properties = table._tbl.tblPr
    margins = _element("tblCellMar")
    for side, size in (("top", 0), ("left", 0), ("bottom", 0), ("right", padding)):
        margins.append(_element(side, w=str(round(size * 20)), type="dxa"))
    _put(properties, margins)
    for index, width in enumerate(widths):
        table.columns[index].width = Pt(width)
        for cell in table.columns[index].cells:
            cell.width = Pt(width)
    for row in table.rows:
        row._tr.get_or_add_trPr().append(_element("cantSplit"))
        if padding:
            # La última columna llega hasta el borde, como las líneas.
            edge = _element("tcMar")
            edge.append(_element("right", w="0", type="dxa"))
            _put(row.cells[-1]._tc.get_or_add_tcPr(), edge)
    return table


def _rule(cells: Sequence[Any], side: str, color: str, size: int = 6) -> None:
    """Línea de una fila. `size` va en octavos de punto."""
    for cell in cells:
        properties = cell._tc.get_or_add_tcPr()
        borders = properties.find(qn("w:tcBorders"))
        if borders is None:
            borders = _element("tcBorders")
            _put(properties, borders)
        line = _element(side, val="single", sz=str(size), space="0", color=LIGHT[color][1:])
        _put(borders, line)


def _write(cell: Any, text: str, style: str, *, right: bool = False) -> Any:
    paragraph = cell.paragraphs[0]
    paragraph.style = style
    paragraph.add_run(text)
    if right:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    return paragraph


def _keep_together(table: Any) -> None:
    for row in table.rows[:-1]:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.keep_with_next = True


# ── Bloques ─────────────────────────────────────────────────────────────────
def _statements(word: Any, document: ReportDocument, block: StatementsBlock, lead: bool) -> None:
    for index, item in enumerate(block.items):
        if index == 0:
            paragraph = word.add_paragraph(style=_LEAD if lead else "Normal")
            paragraph.paragraph_format.keep_with_next = len(block.items) > 1
        elif document.is_next_step(block, index):
            paragraph = word.add_paragraph("→\t", style=_STEP)
        else:
            paragraph = word.add_paragraph(style="List Bullet")
        paragraph.add_run(item.text)
        _reference(paragraph, document.cited(block, item))
        if mark := tag(item):
            run = paragraph.add_run(f"{fmt.NBSP} {mark}")
            run.font.size, run.font.color.rgb = Pt(8.5), _color("ink-2")
    if later := document.later(block):
        word.add_paragraph(later, style=_NOTE)
    _space(word, 5)


def _tile(cell: Any, tile: KpiTile, currency: str, width: float) -> None:
    _write(cell, tile.name, _NOTE).paragraph_format.space_before = Pt(5)
    value = cell.add_paragraph(style=_FIGURE)
    text = fmt.quantity(tile.value, tile.unit, currency)
    # Una cifra larga encoge: con su icono, siempre en una línea.
    size = next((s for s in range(19, 11, -1) if text_width(text, s, STRONG) <= width - 18), 11)
    value.add_run(text).font.size = Pt(size)
    if tile.status is not None:
        value.add_run(" ")
        _picture(value, status_icon(tile.status, 16), 11, HEALTH[tile.status])
    note = cell.add_paragraph(style=_NOTE)
    change = tile_change(tile, currency)
    if change is not None:
        color = {True: "good", False: "critical", None: "ink-2"}[tile.is_improving]
        arrow = note.add_run("▲ " if (tile.delta or 0) > 0 else "▼ ")
        arrow.font.color.rgb = _color(color)
        note.add_run(change + {True: ", mejora", False: ", empeora", None: ""}[tile.is_improving])
    elif tile.delta is not None:
        note.add_run("Sin cambios en la semana")
    if sum(1 for p in tile.trend if p.value is not None) > 1:
        paragraph = cell.add_paragraph(style=_NOTE)
        scene = sparkline([p.value for p in tile.trend], 160, 34, "series-0")
        _picture(paragraph, scene, width, "")


def _kpis(word: Any, block: KpisBlock) -> None:
    columns = 3 if len(block.items) == 3 else 4
    width = _BODY / columns
    for start in range(0, len(block.items), columns):
        tiles = block.items[start : start + columns]
        table = _table(word, 1, [width] * columns, padding=_GAP)
        cells = table.rows[0].cells
        for cell, tile in zip(cells, tiles, strict=False):
            _tile(cell, tile, block.currency, width - _GAP)
        _rule(cells[: len(tiles)], "top", "axis")
        _space(word)


def _space(word: Any, height: float = 8) -> None:
    """Dos tablas seguidas se funden en una: hace falta un párrafo entre ellas."""
    paragraph = word.add_paragraph()
    layout = paragraph.paragraph_format
    layout.space_after, layout.space_before, layout.line_spacing = Pt(0), Pt(0), Pt(height)


def _icon(cell: Any, status: HealthStatus, *, centered: bool = False) -> None:
    paragraph = cell.paragraphs[0]
    paragraph.style = _CELL
    if centered:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _picture(paragraph, status_icon(status, 16), 10.5, HEALTH[status])


def _project_health(word: Any, block: HealthBlock) -> None:
    [row] = block.rows
    summary = digest(row)
    lines = [("Estado general", row.overall, HEALTH[row.overall])]
    lines += [(name, status, f"{HEALTH[status]}. {why}") for name, status, why in summary.problems]
    lines += [
        (HEALTH[status], status, ", ".join(names))
        for status, names in (
            (HealthStatus.GREEN, summary.good),
            (HealthStatus.UNKNOWN, summary.unknown),
        )
        if names
    ]
    table = _table(word, len(lines), [20, 98, _BODY - 118])
    for index, (name, status, text) in enumerate(lines):
        cells = table.rows[index].cells
        _icon(cells[0], status)
        for cell, content in ((cells[1], name), (cells[2], text)):
            run = _write(cell, content, _CELL).runs[0]
            run.font.bold = index == 0
        _rule(cells, "bottom", "axis" if index == len(lines) - 1 else "grid", 4)
    _rule(table.rows[0].cells, "top", "axis")
    _keep_together(table)
    _space(word, 13)


def _portfolio_health(word: Any, block: HealthBlock) -> None:
    if not block.rows:
        return
    names = [DIMENSION[c.dimension] for c in block.rows[0].dimensions]
    titles = ["Proyecto", "General", *(n.replace("Dependencias", "Depend.") for n in names)]
    each = 45.0
    table = _table(word, len(block.rows) + 1, [_BODY - each * (len(names) + 1), *[each] * 8])
    for index, title in enumerate(titles):
        paragraph = _write(table.rows[0].cells[index], title, _HEAD)
        for run in paragraph.runs:
            run.font.size = Pt(8)
        if index:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _header(table)
    for line, row in zip(table.rows[1:], block.rows, strict=True):
        cells = line.cells
        _write(cells[0], row.name, _CELL).runs[0].font.bold = True
        for cell, status in zip(
            cells[1:], (row.overall, *(c.status for c in row.dimensions)), strict=True
        ):
            _icon(cell, status, centered=True)
        _rule(cells, "bottom", "grid", 4)
    if len(block.rows) <= _WHOLE_TABLE:
        _keep_together(table)
    used = legend_statuses(
        [s for r in block.rows for s in (r.overall, *(c.status for c in r.dimensions))]
    )
    legend = word.add_paragraph(style=_NOTE)
    legend.paragraph_format.space_before = Pt(5)
    legend.paragraph_format.space_after = Pt(10)
    for status in used:
        _picture(legend, status_icon(status, 16), 8, "")
        legend.add_run(f"{fmt.NBSP}{HEALTH[status].replace(' ', fmt.NBSP)}     ")


def _header(table: Any) -> None:
    """La primera fila es la cabecera y se repite en cada página."""
    row = table.rows[0]
    row._tr.get_or_add_trPr().append(_element("tblHeader"))
    for cell in row.cells:
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM
    _rule(row.cells, "bottom", "axis")


# ── Gráficos y tablas ───────────────────────────────────────────────────────
def _figure(
    parent: Any, document: ReportDocument, block: ChartBlock, size: float, *, is_named: bool
) -> None:
    """Título, dibujo y notas. `size` es el ancho del dibujo en el lienzo."""
    lines: list[tuple[str, str]] = [] if is_named else [(block.data.title, _CHART)]
    notes = [n for n in (chart_subtitle(block), document.later(block)) if n]
    if notes:
        lines.append((" · ".join(notes), _NOTE))
    for text, style in lines:
        paragraph = _paragraph(parent, style)
        paragraph.add_run(text)
        paragraph.paragraph_format.keep_with_next = True
    paragraph = _paragraph(parent, _NOTE)
    if is_drawable(block.data):
        scene = plot(block.data, size)
        _picture(paragraph, scene, _BODY * size / FULL, chart_caption(block))
    else:
        paragraph.add_run("Sin datos para este gráfico.")
    if block.data.notes:
        paragraph.paragraph_format.keep_with_next = True
        _paragraph(parent, _NOTE).add_run(" ".join(block.data.notes))


def _paragraph(parent: Any, style: str) -> Any:
    """Párrafo nuevo. Una celda ya trae uno vacío, que se aprovecha."""
    last = parent.paragraphs[-1] if hasattr(parent, "_tc") else None
    if last is not None and not last.runs and len(parent.paragraphs) == 1:
        last.style = style
        return last
    return parent.add_paragraph(style=style)


def _pair(word: Any, document: ReportDocument, left: ChartBlock, right: ChartBlock) -> None:
    half = _BODY * HALF / FULL
    table = _table(word, 1, [half, _BODY - 2 * half, half])
    for cell, block in ((table.cell(0, 0), left), (table.cell(0, 2), right)):
        _figure(cell, document, block, HALF, is_named=False)
    _space(word)


def _data_table(word: Any, document: ReportDocument, block: ChartBlock, *, is_named: bool) -> None:
    data = table_data(block.data)
    notes = [n for n in (chart_subtitle(block), document.later(block)) if n]
    if not is_named:
        word.add_paragraph(block.data.title, style=_CHART)
    if notes:
        note = word.add_paragraph(" · ".join(notes), style=_NOTE)
        note.paragraph_format.keep_with_next = True
    if not data.rows:
        word.add_paragraph("No hay nada que listar.", style=_NOTE)
        return

    def measure(text: str, is_title: bool) -> float:
        # Archivo es algo más ancha que Calibri: lo que cabe con ella, cabe.
        return text_width(text, 8.5 if is_title else 9.5, STRONG if is_title else TEXT)

    widths = fit_columns(data, _BODY, measure, 8, icon=13)
    table = _table(word, len(data.rows) + 1, widths, padding=8)
    for cell, column in zip(table.rows[0].cells, data.columns, strict=True):
        _write(cell, column.title, _HEAD, right=column.is_number)
    _header(table)
    for line, row in zip(table.rows[1:], data.rows, strict=True):
        for cell, column, content in zip(line.cells, data.columns, row, strict=True):
            paragraph = cell.paragraphs[0]
            if content.status is not None:
                _picture(paragraph, status_icon(content.status, 16), 8.5, "")
                paragraph.add_run(fmt.NBSP)
            elif content.dot is not None:
                paragraph.add_run(f"●{fmt.NBSP}").font.color.rgb = _color(content.dot)
            _write(cell, content.text, _CELL, right=column.is_number)
        _rule(line.cells, "bottom", "grid", 4)
    if len(data.rows) <= _WHOLE_TABLE:
        _keep_together(table)
    if block.data.notes:
        note = word.add_paragraph(" ".join(block.data.notes), style=_NOTE)
        note.paragraph_format.space_before = Pt(4)
    _space(word)


def _is_table(block: Block) -> bool:
    return isinstance(block, ChartBlock) and block.data.type in (ChartType.TABLE, ChartType.LIST)


def _is_half(block: Block | None) -> bool:
    return isinstance(block, ChartBlock) and block.width == "half" and not _is_table(block)


def _section(word: Any, document: ReportDocument, section: Section, *, is_first: bool) -> None:
    lead = is_first
    pending = list(section.blocks)
    while pending:
        block = pending.pop(0)
        match block:
            case StatementsBlock():
                _statements(word, document, block, lead)
                lead = False
            case TextBlock():
                for text in block.text.split("\n"):
                    if text.strip():
                        word.add_paragraph(text.strip())
            case KpisBlock():
                _kpis(word, block)
            case HealthBlock():
                if document.is_portfolio or len(block.rows) > 1:
                    _portfolio_health(word, block)
                else:
                    _project_health(word, block)
            case ChartBlock() if _is_table(block):
                _data_table(word, document, block, is_named=section.names(block))
            case ChartBlock():
                following = pending[0] if pending else None
                if _is_half(block) and isinstance(following, ChartBlock) and _is_half(following):
                    pending.pop(0)
                    _pair(word, document, block, following)
                else:
                    _figure(word, document, block, FULL, is_named=section.names(block))
                    _space(word)


# ── Portada, pie y fuentes ──────────────────────────────────────────────────
def _masthead(word: Any, document: ReportDocument) -> None:
    owner = word.add_paragraph()
    owner.add_run(document.workspace).font.bold = True
    owner.paragraph_format.space_after = Pt(10)
    word.add_paragraph(document.title, style="Title")
    facts = word.add_paragraph()
    facts.add_run(" · ".join(document.facts)).font.color.rgb = _color("ink-2")
    if document.marks:
        marks = word.add_paragraph()
        marks.add_run(" · ".join(document.marks)).font.bold = True
        marks.paragraph_format.space_after = Pt(12)


def _page_chrome(word: Any, document: ReportDocument) -> None:
    if (zoom := word.settings.element.find(qn("w:zoom"))) is not None:
        # La plantilla de la biblioteca lo deja sin el valor obligatorio.
        zoom.set(qn("w:percent"), "100")
    section = word.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = _MARGIN
    section.top_margin, section.bottom_margin = Mm(20), Mm(19)
    section.header_distance = section.footer_distance = Mm(10)
    section.different_first_page_header_footer = True
    header = section.header.paragraphs[0]
    header.style = _NOTE
    header.add_run(document.title)
    for footer in (section.first_page_footer, section.footer):
        paragraph = footer.paragraphs[0]
        paragraph.style = _NOTE
        paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(_BODY), WD_TAB_ALIGNMENT.RIGHT)
        paragraph.add_run(f"Hecho con {APP_NAME} · {document.dated}\t")
        _field(paragraph, "PAGE")
        paragraph.add_run(" de ")
        _field(paragraph, "NUMPAGES")


def _closing(word: Any, document: ReportDocument) -> None:
    if document.sources:
        word.add_paragraph("Fuentes", style="Heading 1")
        half = (len(document.sources) + 1) // 2
        width = _BODY / 2
        table = _table(word, half, [18, width - 18, 18, width - 18], padding=4)
        for index, source in enumerate(document.sources):
            cells = table.rows[index % half].cells
            offset = 2 * (index // half)
            _bookmark(_write(cells[offset], str(source.number), _NOTE), source.number)
            _write(cells[offset + 1], source.text, _NOTE)
        _space(word)
    for note in document.notes:
        word.add_paragraph(note, style=_NOTE)


def render(document: ReportDocument) -> bytes:
    word = Document()
    _prepare_styles(word)
    _page_chrome(word, document)
    about = word.core_properties
    about.title, about.subject = document.title, document.dated
    about.author = about.last_modified_by = document.author or document.workspace
    about.language, about.comments, about.keywords = "es-ES", f"Hecho con {APP_NAME}", ""
    _masthead(word, document)
    for index, section in enumerate(document.sections()):
        if section.heading:
            word.add_paragraph(section.heading, style="Heading 1")
        _section(word, document, section, is_first=index == 0)
    _closing(word, document)
    target = BytesIO()
    word.save(target)
    return target.getvalue()
