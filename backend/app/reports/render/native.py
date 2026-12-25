"""Gráficos nativos de PowerPoint: se abren con «Editar datos» y cambian con ellos."""

from __future__ import annotations

import math
from typing import Any

from lxml import etree
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_LABEL_POSITION,
    XL_LEGEND_POSITION,
    XL_MARKER_STYLE,
    XL_TICK_MARK,
)
from pptx.enum.chart import XL_TICK_LABEL_POSITION as TICK_LABELS
from pptx.enum.dml import MSO_LINE
from pptx.oxml.ns import qn
from pptx.util import Pt

from app import formatting as fmt
from app.charts.result import ChartData
from app.charts.spec import ChartType, Grain
from app.reports.plot import category_color, series_color
from app.reports.theme import LIGHT, rgb, shorten, text_width
from app.services.sheets import DAY_FORMAT, MONTH_FORMAT, axis_format_of, number_format_of

FONT = "Calibri"
SIZE = 11.0
_LINES = (ChartType.LINE, ChartType.AREA)


def color(name: str) -> RGBColor:
    return RGBColor(*rgb(LIGHT.get(name, name)))


def _kind(data: ChartData) -> Any:
    match data.type:
        case ChartType.BAR:
            return XL_CHART_TYPE.COLUMN_STACKED if data.stacked else XL_CHART_TYPE.COLUMN_CLUSTERED
        case ChartType.HBAR:
            return XL_CHART_TYPE.BAR_STACKED if data.stacked else XL_CHART_TYPE.BAR_CLUSTERED
        case ChartType.SHARE:
            return XL_CHART_TYPE.BAR_STACKED_100
        case ChartType.AREA:
            return XL_CHART_TYPE.AREA_STACKED if data.stacked else XL_CHART_TYPE.AREA
        case _:
            return XL_CHART_TYPE.LINE


def _references(data: ChartData) -> list[tuple[str, float]]:
    """Valores de referencia que puede dibujar el gráfico: solo los de líneas."""
    if data.type is not ChartType.LINE:
        return []
    return [(r.label, r.value) for r in data.references if r.axis == "y"]


def reference_note(data: ChartData) -> str | None:
    """Los que no puede dibujar, por escrito."""
    if data.type in (ChartType.LINE, ChartType.SCATTER) or not data.references:
        return None
    return " · ".join(r.label for r in data.references)


def chart_height(data: ChartData, limit: float) -> float:
    """Alto que pide el gráfico: con pocas barras, no hace falta llenar la diapositiva."""
    if data.type is ChartType.SHARE:
        return min(limit, 130.0)
    if data.type is not ChartType.HBAR:
        return limit
    groups = 1 if data.stacked else len(data.series)
    legend = 28 if len(data.series) > 1 else 0
    return min(limit, 34 + legend + len(data.categories) * (22 + 12 * groups))


def add_chart(shapes: Any, data: ChartData, box: tuple[float, float, float, float]) -> Any:
    """Añade el gráfico en (x, y, ancho, alto) y devuelve su marco."""
    if data.type is ChartType.SCATTER:
        return _scatter(shapes, data, box)
    unit = data.y.unit if data.y and data.y.unit else ""
    number_format = "General" if unit == "points" else number_format_of(unit, data.currency)
    source = CategoryChartData(number_format=number_format)
    # Las líneas van sobre un eje de fechas: se etiqueta una de cada tantas semanas.
    has_dates = data.type in _LINES and all(c.date for c in data.categories)
    room = box[2] * 0.34
    if data.type is ChartType.SHARE:
        source.categories = [data.title]
        for category, value in zip(data.categories, data.series[0].values, strict=True):
            source.add_series(category.label, [value])
    else:
        source.categories = [
            c.date if has_dates else shorten(c.label, room, SIZE) for c in data.categories
        ]
        for series in data.series:
            values = [None if v is None else round(v, 4) for v in series.values]
            source.add_series(series.label, values)
        for label, value in _references(data):
            source.add_series(label, [value] * len(data.categories))
    frame = shapes.add_chart(_kind(data), *(Pt(v) for v in box), source)
    chart = frame.chart
    chart.font.size, chart.font.name = Pt(SIZE), FONT
    chart.font.color.rgb = color("ink-2")
    chart.has_title = False
    plot = chart.plots[0]
    _paint(plot, data)
    _axes(chart, data, box[2], has_dates=has_dates)
    is_single = len(plot.series) == 1
    chart.has_legend = not is_single
    if chart.has_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        chart.legend.font.size, chart.legend.font.name = Pt(SIZE), FONT
        chart.legend.font.color.rgb = color("ink-2")
    if data.type is ChartType.SHARE:
        _share_labels(plot, data)
    elif is_single:
        _value_labels(plot, data, box[2], number_format)
    return frame


def _paint(plot: Any, data: ChartData) -> None:
    if data.type in (ChartType.BAR, ChartType.HBAR, ChartType.SHARE):
        groups = 1 if data.stacked or data.type is ChartType.SHARE else len(data.series)
        plot.gap_width = 70 if groups == 1 else 60
        plot.overlap = 100 if data.stacked or data.type is ChartType.SHARE else -4
    known = len(data.categories) if data.type is ChartType.SHARE else len(data.series)
    for index, series in enumerate(plot.series):
        if index >= known:
            # Valor de referencia: discontinuo y en gris, no es una serie más.
            line = series.format.line
            line.color.rgb, line.width = color("ink-2"), Pt(1.5)
            line.dash_style, series.smooth = MSO_LINE.DASH, False
            series.marker.style = XL_MARKER_STYLE.NONE
            continue
        if data.type is ChartType.SHARE:
            name = category_color(data.categories[index], f"series-{index % 8}")
        else:
            name = series_color(data.series[index], index)
        if data.type is ChartType.LINE:
            line = series.format.line
            line.color.rgb, line.width, series.smooth = color(name), Pt(2.25), False
            series.marker.style = XL_MARKER_STYLE.NONE
            continue
        fill = series.format.fill
        fill.solid()
        fill.fore_color.rgb = color(name)
        if data.type is ChartType.AREA:
            if not data.stacked:
                # Un velo bajo la línea: el relleno entero taparía la rejilla.
                tint = fill._xPr.find(f".//{qn('a:srgbClr')}")
                etree.SubElement(tint, qn("a:alpha")).set("val", "16000")
                line = series.format.line
                line.color.rgb, line.width = color(name), Pt(2.25)
            continue
        # Una línea del color del fondo separa los tramos.
        series.format.line.color.rgb, series.format.line.width = color("surface"), Pt(1)
        series.invert_if_negative = False
        if len(data.series) == 1 and data.type is not ChartType.SHARE:
            for position, category in enumerate(data.categories):
                own = category_color(category, name)
                if own != name:
                    point = series.points[position].format.fill
                    point.solid()
                    point.fore_color.rgb = color(own)


def _axes(chart: Any, data: ChartData, width: float, *, has_dates: bool) -> None:
    names, values = chart.category_axis, chart.value_axis
    if data.type is ChartType.SHARE:
        names.visible = values.visible = False
        values.has_major_gridlines = False
        return
    names.format.line.color.rgb = color("axis")
    names.major_tick_mark = values.major_tick_mark = XL_TICK_MARK.NONE
    # Los nombres van siempre en el borde, también con valores negativos.
    names.tick_label_position = TICK_LABELS.LOW
    names.has_major_gridlines = False
    values.format.line.fill.background()
    values.has_major_gridlines = True
    values.major_gridlines.format.line.color.rgb = color("grid")
    values.major_gridlines.format.line.width = Pt(0.75)
    unit = data.y.unit if data.y and data.y.unit else ""
    values.tick_labels.number_format = axis_format_of(unit, data.currency)
    values.tick_labels.number_format_is_linked = False
    numbers = [v for s in data.series for v in s.values if v is not None]
    if unit in ("pct", "chance") and numbers and min(numbers) >= 0:
        values.minimum_scale = 0
        if 60 < max(numbers) <= 100:
            values.maximum_scale = 100
    if data.type is ChartType.HBAR:
        names.reverse_order = True
        if len(data.series) == 1:
            # Con la cifra junto a cada barra, el eje sobra.
            values.visible = values.has_major_gridlines = False
        else:
            values.tick_label_position = TICK_LABELS.HIGH
        return
    _thin_labels(names, data, width, has_dates=has_dates)


def _thin_labels(axis: Any, data: ChartData, width: float, *, has_dates: bool) -> None:
    """Etiqueta una de cada tantas categorías si no caben todas. Nunca inclinadas."""
    if not data.categories:
        return
    axis.tick_labels.font.size = Pt(SIZE)
    properties = axis._element.txPr.find(qn("a:bodyPr"))
    properties.set("rot", "0")
    properties.set("vert", "horz")
    widest = max(text_width(c.label, SIZE) for c in data.categories) + 10
    each = (width - 60) / len(data.categories)
    step = 1 if data.x is None or data.x.kind != "time" else math.ceil(widest / each)
    if has_dates:
        is_month = data.x is not None and data.x.grain is Grain.MONTH
        axis.tick_labels.number_format = MONTH_FORMAT if is_month else DAY_FORMAT
        axis.tick_labels.number_format_is_linked = False
        for name, value in (
            ("baseTimeUnit", "months" if is_month else "days"),
            ("majorUnit", str(step if is_month else 7 * step)),
            ("majorTimeUnit", "months" if is_month else "days"),
        ):
            for old in axis._element.findall(qn(f"c:{name}")):
                axis._element.remove(old)
            etree.SubElement(axis._element, qn(f"c:{name}")).set("val", value)
    elif step > 1:
        skip = etree.SubElement(axis._element, qn("c:tickLblSkip"))
        skip.set("val", str(step))
        # El esquema exige este orden: tickLblSkip va antes de noMultiLvlLbl.
        last = axis._element.find(qn("c:noMultiLvlLbl"))
        if last is not None:
            last.addprevious(skip)


def _value_labels(plot: Any, data: ChartData, width: float, number_format: str) -> None:
    """Con una sola serie, cada barra lleva su cifra; una línea, solo la última."""
    [series] = data.series
    if data.type in _LINES:
        last = max((i for i, v in enumerate(series.values) if v is not None), default=None)
        if last is None or data.type is ChartType.AREA:
            return
        point = plot.series[0].points[last]
        point.marker.style, point.marker.size = XL_MARKER_STYLE.CIRCLE, 8
        point.marker.format.fill.solid()
        point.marker.format.fill.fore_color.rgb = color(series_color(series, 0))
        point.marker.format.line.color.rgb = color("surface")
        unit = data.y.unit if data.y and data.y.unit else "number"
        frame = point.data_label.text_frame
        frame.text = fmt.quantity(series.values[last], unit, data.currency)
        run = frame.paragraphs[0].runs[0]
        run.font.size, run.font.bold, run.font.name = Pt(SIZE + 1), True, FONT
        run.font.color.rgb = color("ink")
        point.data_label.position = XL_LABEL_POSITION.ABOVE
        return
    each = (width - 60) / max(len(data.categories), 1)
    if data.type is ChartType.BAR and each < 34:
        return
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.number_format, labels.number_format_is_linked = number_format, False
    labels.show_value = True
    labels.position = XL_LABEL_POSITION.OUTSIDE_END
    labels.font.size, labels.font.name = Pt(SIZE), FONT
    labels.font.color.rgb = color("ink")


def _share_labels(plot: Any, data: ChartData) -> None:
    values = data.series[0].values
    total = sum(v for v in values if v) or 1
    for index, series in enumerate(plot.series):
        value = values[index]
        if not value or value / total < 0.06:
            continue
        name = category_color(data.categories[index], f"series-{index % 8}")
        labels = series.data_labels
        labels.show_value, labels.number_format_is_linked = True, False
        labels.number_format = number_format_of(
            data.y.unit if data.y and data.y.unit else "", data.currency
        )
        labels.font.size, labels.font.bold, labels.font.name = Pt(SIZE + 1), True, FONT
        labels.font.color.rgb = color(f"on-{name}")


def _scatter(shapes: Any, data: ChartData, box: tuple[float, float, float, float]) -> Any:
    units = [axis.unit if axis and axis.unit else "" for axis in (data.x, data.y)]
    source = XyChartData()
    series = source.add_series(data.title)
    for point in data.points:
        series.add_data_point(point.x, point.y)
    frame = shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, *(Pt(v) for v in box), source)
    chart = frame.chart
    chart.has_title = chart.has_legend = False
    chart.font.size, chart.font.name = Pt(SIZE), FONT
    chart.font.color.rgb = color("ink-2")
    drawn = chart.plots[0].series[0]
    drawn.format.line.fill.background()
    drawn.marker.style, drawn.marker.size = XL_MARKER_STYLE.CIRCLE, 9
    drawn.marker.format.fill.solid()
    drawn.marker.format.fill.fore_color.rgb = color("series-0")
    drawn.marker.format.line.color.rgb = color("surface")
    for axis, about, unit in (
        (chart.category_axis, data.x, units[0]),
        (chart.value_axis, data.y, units[1]),
    ):
        axis.major_tick_mark = XL_TICK_MARK.NONE
        axis.format.line.color.rgb = color("axis")
        axis.has_major_gridlines = True
        axis.major_gridlines.format.line.color.rgb = color("grid")
        axis.tick_labels.number_format = axis_format_of(unit, data.currency)
        axis.tick_labels.number_format_is_linked = False
        if about is not None:
            axis.has_title = True
            axis.axis_title.text_frame.text = about.label
            run = axis.axis_title.text_frame.paragraphs[0].runs[0]
            run.font.size, run.font.bold, run.font.name = Pt(SIZE), False, FONT
            run.font.color.rgb = color("ink-2")
    if len(data.points) <= 16:
        for index, point in enumerate(data.points):
            label = drawn.points[index].data_label
            label.text_frame.text = shorten(point.label, 130, SIZE)
            run = label.text_frame.paragraphs[0].runs[0]
            run.font.size, run.font.name = Pt(SIZE - 1), FONT
            run.font.color.rgb = color("ink")
            label.position = XL_LABEL_POSITION.RIGHT
    return frame
