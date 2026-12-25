"""Informe en Excel: el texto, los indicadores y, por cada gráfico, sus datos y su gráfico.

Los números van como números, con su formato, para seguir trabajando con ellos.
"""

from __future__ import annotations

import datetime as dt
import re
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import AreaChart, BarChart, LineChart, ScatterChart
from openpyxl.chart import Reference as Cells
from openpyxl.chart import Series as ChartSeries
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.marker import DataPoint, Marker
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.brand import APP_NAME
from app.charts.describe import table_of
from app.charts.result import Cell, ChartData, Column
from app.charts.spec import ChartType, Grain
from app.labels import DIMENSION, HEALTH
from app.reports.blocks import ChartBlock, HealthBlock, KpisBlock, StatementsBlock, TextBlock
from app.reports.document import ReportDocument, chart_subtitle, tag
from app.reports.plot import category_color, is_drawable, series_color
from app.reports.render.tables import TINTS
from app.reports.theme import LIGHT
from app.schemas.domain import HealthStatus
from app.services.sheets import (
    DAY_FORMAT,
    FONT,
    MONTH_FORMAT,
    axis_format_of,
    number_format_of,
    write_cell,
    write_table,
)
from app.services.sheets import Column as SheetColumn

_TITLE = Font(name=FONT, bold=True, size=14)
_STRONG = Font(name=FONT, bold=True)
_QUIET = Font(name=FONT, color=LIGHT["ink-2"][1:])
_CHART_WIDTH, _CHART_HEIGHT = 18.0, 9.5


class _Book:
    """Libro en el que cada hoja tiene un nombre válido y único."""

    def __init__(self) -> None:
        self.book = Workbook()
        self.book.remove(self.book.active)
        self._names: set[str] = set()

    def sheet(self, name: str) -> Worksheet:
        clean = re.sub(r"[\[\]:*?/\\']", " ", name).strip()[:31].rstrip() or "Hoja"
        unique, number = clean, 2
        while unique.casefold() in self._names:
            unique = f"{clean[: 31 - len(str(number)) - 1]} {number}"
            number += 1
        self._names.add(unique.casefold())
        sheet = self.book.create_sheet(unique)
        sheet.sheet_view.showGridLines = False
        sheet.page_setup.orientation, sheet.page_setup.paperSize = "landscape", 9
        sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        return sheet


def _heading(sheet: Worksheet, title: str, *notes: str | None) -> int:
    """Título y notas. Devuelve la fila donde empieza lo demás."""
    write_cell(sheet, 1, 1, title).font = _TITLE
    row = 2
    for note in notes:
        if note:
            write_cell(sheet, row, 1, note).font = _QUIET
            row += 1
    return row + 1


# ── Texto ───────────────────────────────────────────────────────────────────
def _text(book: _Book, document: ReportDocument) -> None:
    sheet = book.sheet("Informe")
    top = _heading(
        sheet,
        document.title,
        " · ".join([document.workspace, *document.facts]),
        " · ".join(document.marks) or None,
    )
    rows: list[list[Any]] = []
    for section in document.sections():
        heading = section.heading or "Resumen"
        for block in section.blocks:
            match block:
                case StatementsBlock():
                    for item in block.items:
                        cited = ", ".join(str(n) for n in document.cited(block, item))
                        rows.append([heading, item.text, tag(item) or "Hecho", cited])
                case TextBlock():
                    rows += [
                        [heading, t.strip(), "Texto propio", ""]
                        for t in block.text.split("\n")
                        if t.strip()
                    ]
                case _:
                    continue
    columns = [
        SheetColumn("Apartado", 26, wrap=True),
        SheetColumn("Texto", 96, wrap=True),
        SheetColumn("Tipo", 18, wrap=True),
        SheetColumn("Fuentes", 10, wrap=True),
    ]
    end = write_table(sheet, columns, rows, top=top)
    sheet.freeze_panes = sheet.cell(row=top + 1, column=1)
    if rows:
        sheet.auto_filter.ref = f"A{top}:D{end - 1}"


def _sources(book: _Book, document: ReportDocument) -> None:
    sheet = book.sheet("Fuentes")
    top = _heading(sheet, "Fuentes")
    rows: list[list[Any]] = [
        [s.number, s.citation, s.modified_at.date() if s.modified_at else None]
        for s in document.sources
    ]
    columns = [
        SheetColumn("N.º", 8),
        SheetColumn("Fuente", 70, wrap=True),
        SheetColumn("Fecha del dato", 16, "date"),
    ]
    row = write_table(sheet, columns, rows, top=top) + 1
    for note in (*document.notes, f"Hecho con {APP_NAME}."):
        cell = write_cell(sheet, row, 2, note)
        cell.alignment, cell.font = Alignment(vertical="top", wrap_text=True), _QUIET
        row += 1


# ── Indicadores y salud ─────────────────────────────────────────────────────
def _status(cell: Any, status: HealthStatus | None) -> None:
    if status is not None:
        cell.fill = PatternFill("solid", fgColor=TINTS[status])


def _kpis(book: _Book, document: ReportDocument, block: KpisBlock) -> None:
    sheet = book.sheet("Indicadores")
    top = _heading(sheet, "Indicadores", document.later(block) or document.dated)
    columns = [
        SheetColumn("Indicador", 34),
        SheetColumn("Valor", 14),
        SheetColumn("En la semana", 14),
        SheetColumn("Objetivo", 12),
        SheetColumn("Estado", 14),
        SheetColumn("Qué mide", 70, wrap=True),
    ]
    rows = [
        [
            tile.name,
            tile.value,
            tile.delta,
            tile.target,
            HEALTH[tile.status] if tile.status else "",
            tile.description,
        ]
        for tile in block.items
    ]
    after = write_table(sheet, columns, rows, top=top) + 1
    for offset, tile in enumerate(block.items, start=1):
        for column in (2, 4):
            cell = sheet.cell(row=top + offset, column=column)
            cell.number_format = number_format_of(tile.unit, block.currency)
        change = "points" if tile.unit in ("pct", "chance") else tile.unit
        sheet.cell(row=top + offset, column=3).number_format = _signed(change, block.currency)
        _status(sheet.cell(row=top + offset, column=5), tile.status)
    # Todos los indicadores comparten las mismas semanas.
    weeks = [p.label for p in max((t.trend for t in block.items), key=len, default=[])]
    if len(weeks) < 2:
        return
    write_cell(sheet, after, 1, "Evolución semanal").font = _STRONG
    trends = [{p.label: p.value for p in tile.trend} for tile in block.items]
    history = [[_monday(w, block.as_of), *(trend.get(w) for trend in trends)] for w in weeks]
    titles = [SheetColumn("Semana del", 34, "date"), *(_column(t.name, 14) for t in block.items)]
    write_table(sheet, titles, history, top=after + 1)
    for index, tile in enumerate(block.items, start=2):
        for row in range(after + 2, after + 2 + len(history)):
            sheet.cell(row=row, column=index).number_format = number_format_of(
                tile.unit, block.currency
            )


def _monday(week: str, today: dt.date) -> dt.date:
    """Lunes de una semana ISO («2026-W41»). El último punto es el día del informe."""
    match = re.fullmatch(r"(\d{4})-W(\d{2})", week)
    return dt.date.fromisocalendar(int(match[1]), int(match[2]), 1) if match else today


def _column(title: str, width: float, kind: str = "") -> SheetColumn:
    """Ancho suficiente para no partir ninguna palabra de la cabecera."""
    longest = max((len(word) for word in title.split()), default=0)
    return SheetColumn(title, max(width, longest * 1.25 + 2), kind)


def _signed(unit: str, currency: str) -> str:
    plain = number_format_of(unit, currency)
    return "+General;-General;0" if plain == "General" else f"+{plain};-{plain};{plain}"


def _health(book: _Book, document: ReportDocument, block: HealthBlock) -> None:
    if not block.rows:
        return
    sheet = book.sheet("Salud")
    note = f"Calculada con las reglas v{block.rules_version}"
    if len(block.rows) == 1:
        [row] = block.rows
        top = _heading(sheet, f"Salud de {row.name}", note, document.later(block))
        columns = [
            SheetColumn("Dimensión", 22),
            SheetColumn("Estado", 16),
            SheetColumn("Motivo", 80, wrap=True),
        ]
        lines = [("General", row.overall, "")]
        lines += [(DIMENSION[c.dimension], c.status, c.reason or "") for c in row.dimensions]
        write_table(sheet, columns, [[n, HEALTH[s], why] for n, s, why in lines], top=top)
        for offset, (_, status, _) in enumerate(lines, start=1):
            _status(sheet.cell(row=top + offset, column=2), status)
        return
    top = _heading(sheet, "Salud de cada proyecto", note, document.later(block))
    names = [DIMENSION[c.dimension] for c in block.rows[0].dimensions]
    columns = [SheetColumn("Proyecto", 32), *(SheetColumn(n, 15) for n in ("General", *names))]
    states = [[r.overall, *(c.status for c in r.dimensions)] for r in block.rows]
    rows = [
        [r.name, *(HEALTH[s] for s in line)] for r, line in zip(block.rows, states, strict=True)
    ]
    write_table(sheet, columns, rows, top=top)
    for row_offset, line in enumerate(states, start=1):
        for column, status in enumerate(line, start=2):
            _status(sheet.cell(row=top + row_offset, column=column), status)
    sheet.freeze_panes = sheet.cell(row=top + 1, column=2)


# ── Gráficos ────────────────────────────────────────────────────────────────
def _value(cell: Cell, column: Column) -> Any:
    if cell.label is not None and column.kind != "number":
        return cell.label
    if isinstance(cell.value, bool):
        return "Sí" if cell.value else "No"
    if column.kind == "date" and isinstance(cell.value, str):
        return dt.date.fromisoformat(cell.value)
    return cell.value


def _chart_sheet(book: _Book, document: ReportDocument, block: ChartBlock) -> None:
    data = block.data
    sheet = book.sheet(data.title)
    top = _heading(sheet, data.title, chart_subtitle(block), document.later(block))
    table = table_of(data)
    has_dates = data.type not in (ChartType.SCATTER, ChartType.HEATMAP) and any(
        c.date for c in data.categories
    )
    first_width = 14 if has_dates else 34
    columns = [
        _column(
            c.label,
            first_width if i == 0 else 14 if c.kind in ("number", "date", "flag") else 26,
            "date" if c.kind == "date" or (has_dates and i == 0) else "",
        )
        for i, c in enumerate(table.columns)
    ]
    rows = [[_value(c, k) for c, k in zip(r, table.columns, strict=True)] for r in table.rows]
    if has_dates:
        # La fecha de verdad, para poder ordenar y filtrar por ella.
        for row, category in zip(rows, data.categories, strict=True):
            row[0] = category.date or row[0]
    after = write_table(sheet, columns, rows, top=top)
    for index, column in enumerate(table.columns, start=1):
        if column.kind == "number":
            for row_number in range(top + 1, after):
                sheet.cell(row=row_number, column=index).number_format = number_format_of(
                    column.unit, data.currency
                )
    sheet.freeze_panes = sheet.cell(row=top + 1, column=1)
    if data.notes:
        write_cell(sheet, after + 1, 1, " ".join(data.notes)).font = _QUIET
    if data.type is ChartType.HEATMAP and rows:
        area = f"B{top + 1}:{get_column_letter(len(columns))}{after - 1}"
        low, high = LIGHT["heat-0"][1:], LIGHT["heat-6"][1:]
        scale = ColorScaleRule(start_type="min", start_color=low, end_type="max", end_color=high)
        sheet.conditional_formatting.add(area, scale)
    elif is_drawable(data):
        chart = _native(sheet, data, top, len(rows))
        sheet.add_chart(chart, f"{get_column_letter(len(columns) + 2)}{top}")


def _paint(series: Any, color: str, *, line: bool) -> None:
    solid = LIGHT.get(color, color)[1:]
    if line:
        series.graphicalProperties.line.solidFill = solid
        series.graphicalProperties.line.width = 22000
        series.smooth = False
        series.marker = Marker(symbol="none")
    else:
        series.graphicalProperties.solidFill = solid
        series.graphicalProperties.line.noFill = True


def _native(sheet: Worksheet, data: ChartData, top: int, count: int) -> Any:
    """El mismo gráfico, hecho con los de Excel: cambia si cambian los datos."""
    if data.type is ChartType.SCATTER:
        return _scatter(sheet, data, top, count)
    labels = Cells(sheet, min_col=1, min_row=top + 1, max_row=top + count)
    values = Cells(sheet, min_col=2, max_col=1 + len(data.series), min_row=top, max_row=top + count)
    chart: Any
    is_line = data.type is ChartType.LINE
    if data.type in (ChartType.LINE, ChartType.AREA):
        chart = LineChart() if is_line else AreaChart()
        chart.grouping = "stacked" if data.stacked and not is_line else "standard"
    else:
        chart = BarChart()
        chart.type = "bar" if data.type is ChartType.HBAR else "col"
        chart.gapWidth = 60
        if data.type is ChartType.SHARE:
            return _share(sheet, data, top)
        if data.stacked:
            chart.grouping, chart.overlap = "stacked", 100
        else:
            chart.overlap = -5
    chart.add_data(values, titles_from_data=True)
    chart.set_categories(labels)
    for index, (series, source) in enumerate(zip(chart.series, data.series, strict=True)):
        _paint(series, series_color(source, index), line=is_line)
    if len(data.series) == 1 and not is_line and data.type is not ChartType.AREA:
        base = series_color(data.series[0], 0)
        for position, category in enumerate(data.categories):
            color = category_color(category, base)
            if color != base:
                point = DataPoint(idx=position)
                point.graphicalProperties = GraphicalProperties(solidFill=LIGHT[color][1:])
                chart.series[0].dPt.append(point)
        _label(
            chart, number_format_of(data.y.unit if data.y and data.y.unit else "", data.currency)
        )
    if data.type is ChartType.HBAR:
        # De arriba abajo, en el mismo orden que la tabla.
        chart.x_axis.scaling.orientation = "maxMin"
        chart.y_axis.crosses = "max"
        # Los nombres, a la izquierda del todo aunque haya barras negativas.
        chart.x_axis.tickLblPos = "low"
    return _finish(chart, data, len(data.series) > 1)


def _label(chart: Any, number_format: str) -> None:
    labels = DataLabelList()
    labels.showVal = True
    labels.showSerName = labels.showCatName = labels.showLegendKey = labels.showPercent = False
    labels.numFmt = number_format
    chart.series[0].dLbls = labels


def _share(sheet: Worksheet, data: ChartData, top: int) -> Any:
    """Partes de un todo: una sola barra al 100 %, con una serie por parte."""
    chart = BarChart()
    chart.type, chart.grouping, chart.overlap, chart.gapWidth = "bar", "percentStacked", 100, 40
    for offset, category in enumerate(data.categories):
        row = top + 1 + offset
        series = ChartSeries(
            Cells(sheet, min_col=2, min_row=row, max_row=row), title=category.label
        )
        _paint(series, category_color(category, f"series-{offset % 8}"), line=False)
        chart.series.append(series)
    chart.x_axis.delete = True
    return _finish(chart, data, has_legend=True, number_format="0%")


def _scatter(sheet: Worksheet, data: ChartData, top: int, count: int) -> Any:
    chart = ScatterChart()
    chart.style, chart.scatterStyle = 13, "lineMarker"
    xs = Cells(sheet, min_col=2, min_row=top + 1, max_row=top + count)
    ys = Cells(sheet, min_col=3, min_row=top + 1, max_row=top + count)
    series = ChartSeries(ys, xs, title=data.title)
    series.graphicalProperties = GraphicalProperties()
    series.graphicalProperties.line.noFill = True
    series.marker = Marker(symbol="circle", size=8)
    series.marker.graphicalProperties = GraphicalProperties(solidFill=LIGHT["series-0"][1:])
    chart.series.append(series)
    if data.x and data.y:
        chart.x_axis.title, chart.y_axis.title = data.x.label, data.y.label
        chart.x_axis.number_format = axis_format_of(data.x.unit or "", data.currency)
    return _finish(chart, data, has_legend=False)


def _finish(chart: Any, data: ChartData, has_legend: bool, number_format: str | None = None) -> Any:
    chart.width, chart.height = _CHART_WIDTH, _CHART_HEIGHT
    if data.type is ChartType.HBAR:
        chart.height = max(6.0, 1.6 + 0.75 * len(data.categories) * max(1, len(data.series) * 0.7))
    unit = data.y.unit if data.y and data.y.unit else ""
    chart.y_axis.number_format = number_format or axis_format_of(unit, data.currency)
    numbers = [v for s in data.series for v in s.values if v is not None]
    if unit in ("pct", "chance") and numbers and 60 < max(numbers) <= 100:
        chart.y_axis.scaling.max = 100
    chart.y_axis.majorGridlines.spPr = GraphicalProperties(ln=None)
    chart.y_axis.majorGridlines.spPr.line.solidFill = LIGHT["grid"][1:]
    if any(c.date for c in data.categories):
        is_week = data.x is not None and data.x.grain is Grain.WEEK
        chart.x_axis.number_format = DAY_FORMAT if is_week else MONTH_FORMAT
    # Por defecto openpyxl deja los ejes ocultos.
    chart.x_axis.delete = data.type is ChartType.SHARE
    chart.y_axis.delete = False
    if has_legend:
        chart.legend.position = "b"
    else:
        chart.legend = None
    return chart


def render(document: ReportDocument) -> bytes:
    book = _Book()
    _text(book, document)
    for block in document.blocks:
        match block:
            case KpisBlock():
                _kpis(book, document, block)
            case HealthBlock():
                _health(book, document, block)
            case ChartBlock():
                _chart_sheet(book, document, block)
            case _:
                continue
    _sources(book, document)
    about = book.book.properties
    about.title, about.subject = document.title, document.dated
    about.creator = document.author or document.workspace
    target = BytesIO()
    book.book.save(target)
    return target.getvalue()
