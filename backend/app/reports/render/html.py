"""Informe en un solo fichero HTML: se abre sin conexión y no carga nada de fuera.

No lleva scripts. Los gráficos son SVG y cada uno trae debajo sus datos en una tabla.
"""

from __future__ import annotations

from base64 import b64encode
from collections.abc import Iterable, Sequence
from functools import lru_cache
from html import escape
from pathlib import Path

from app import formatting as fmt
from app.brand import APP_NAME
from app.charts.describe import table_of
from app.charts.result import ChartData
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
from app.reports.icons import arrow, brand_mark, status_icon
from app.reports.plot import FULL, HALF, is_drawable, plot, sparkline
from app.reports.render.tables import TableCell, legend_statuses, table_data
from app.reports.scene import Dot, Scene
from app.reports.svg import to_svg
from app.reports.theme import DARK, DISPLAY, FONTS, LIGHT, STRONG, TEXT
from app.schemas.domain import HealthStatus

_STYLES = Path(__file__).with_name("report.css")


@lru_cache(maxsize=1)
def _style() -> str:
    faces = "".join(
        f'@font-face{{font-family:"{family}";font-weight:{weight};font-display:swap;'
        f"src:url(data:font/woff2;base64,{_font(name)}) format('woff2')}}"
        for name, family, weight in (
            (TEXT, "Archivo", 400),
            (STRONG, "Archivo", 600),
            (DISPLAY, "Archivo Display", 700),
        )
    )
    tokens = "".join(
        f"--{name}:{color if color == DARK[name] else f'light-dark({color},{DARK[name]})'};"
        for name, color in LIGHT.items()
    )
    return f"{faces}:root{{{tokens}}}{_STYLES.read_text(encoding='utf-8')}"


def _font(name: str) -> str:
    return b64encode((FONTS / f"{name}.woff2").read_bytes()).decode()


def _css(name: str) -> str:
    return f' class="{name}"' if name else ""


def _element(name: str, body: str, css: str = "") -> str:
    return f"<{name}{_css(css)}>{body}</{name}>"


def _icon(status: HealthStatus, size: float = 15) -> str:
    return to_svg(status_icon(status, size), label=HEALTH[status])


def _quiet_icon(status: HealthStatus, size: float = 15) -> str:
    """El estado ya está escrito al lado: el icono no se lee dos veces."""
    return to_svg(status_icon(status, size), decorative=True)


# ── Bloques ─────────────────────────────────────────────────────────────────
def _statements(document: ReportDocument, block: StatementsBlock, *, lead: bool) -> str:
    parts: list[str] = []
    points: list[str] = []
    for index, item in enumerate(block.items):
        text = escape(item.text)
        if numbers := document.cited(block, item):
            links = ", ".join(
                f'<a href="#fuente-{n}" aria-label="Fuente {n}">{n}</a>' for n in numbers
            )
            text += f"<sup>{links}</sup>"
        if mark := tag(item):
            text += f' <span class="tag">{escape(mark)}</span>'
        if index == 0:
            parts.append(_element("p", text, "lead" if lead else ""))
        elif points and document.is_next_step(block, index):
            step = f'<div class="step"><span aria-hidden="true">→</span><span>{text}</span></div>'
            points[-1] += step
        else:
            points.append(text)
    if points:
        parts.append(_element("ul", "".join(_element("li", p) for p in points), "points"))
    if later := document.later(block):
        parts.append(_element("p", later, "quiet"))
    return "".join(parts)


def _tile(tile: KpiTile, currency: str) -> str:
    icon = _icon(tile.status, 17) if tile.status else ""
    value = fmt.quantity(tile.value, tile.unit, currency)
    parts = [
        _element("dt", escape(tile.name)),
        # «más del 99 %» va más pequeño para caber en una línea.
        _element("dd", value + icon, "value long" if len(value) > 9 else "value"),
    ]
    change = tile_change(tile, currency)
    note = ""
    if change is not None:
        color = {True: "good", False: "critical", None: "ink-2"}[tile.is_improving]
        note = to_svg(arrow((tile.delta or 0) > 0, color, 8), decorative=True)
        effect = {True: ", mejora", False: ", empeora", None: ""}[tile.is_improving]
        note += f"<span>{change}{effect}</span>"
    elif tile.delta is not None:
        note = "Sin cambios en la semana"
    parts.append(_element("dd", note, "change"))
    if sum(1 for p in tile.trend if p.value is not None) > 1:
        line = sparkline([p.value for p in tile.trend], 170, 34, "series-0")
        parts.append(_element("dd", to_svg(line, decorative=True), "trend"))
    return _element("div", "".join(parts))


def _project_health(block: HealthBlock) -> str:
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
    items = (
        f"<li>{_quiet_icon(status)}<span>{escape(name)}</span><span>{escape(text)}</span></li>"
        for name, status, text in lines
    )
    return _element("ul", "".join(items), "causes")


def _portfolio_health(block: HealthBlock) -> str:
    if not block.rows:
        return ""
    names = [DIMENSION[c.dimension] for c in block.rows[0].dimensions]
    head = "".join(f'<th scope="col">{n}</th>' for n in ("Proyecto", "General", *names))
    rows = []
    for row in block.rows:
        states = (row.overall, *(c.status for c in row.dimensions))
        cells = "".join(_element("td", _icon(status)) for status in states)
        rows.append(f'<tr><th scope="row">{escape(row.name)}</th>{cells}</tr>')
    used = legend_statuses(
        [s for r in block.rows for s in (r.overall, *(c.status for c in r.dimensions))]
    )
    legend = "".join(_element("li", _quiet_icon(s, 12) + HEALTH[s]) for s in used)
    table = f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    return _scroll(table, "Salud de cada proyecto", "health") + _element("ul", legend, "legend")


# ── Gráficos y tablas ───────────────────────────────────────────────────────
def _scroll(table: str, label: str, css: str = "") -> str:
    """Contenedor desplazable, también con el teclado."""
    return (
        f'<div class="{f"scroll {css}".strip()}" tabindex="0" role="region" '
        f'aria-label="{escape(label)}">{table}</div>'
    )


def _cell(cell: TableCell, css: str) -> str:
    text = escape(cell.text)
    if cell.status is not None:
        text = f'<span class="state">{_quiet_icon(cell.status, 11)}{text}</span>'
    elif cell.dot is not None:
        dot = to_svg(Scene(9, 9, [Dot(4.5, 4.5, 4, cell.dot)]), decorative=True)
        text = f'<span class="state">{dot}{text}</span>'
    return _element("td", text, css)


def _table(data: ChartData, label: str) -> str:
    table = table_data(data)
    kinds = [
        "number" if c.is_number else "date" if source.kind == "date" else ""
        for c, source in zip(table.columns, data.columns, strict=True)
    ]
    head = "".join(
        f'<th scope="col"{_css(kind)}>{escape(column.title)}</th>'
        for column, kind in zip(table.columns, kinds, strict=True)
    )
    body = []
    for row in table.rows:
        first = f'<th scope="row">{escape(row[0].text)}</th>'
        rest = "".join(_cell(c, k) for c, k in zip(row[1:], kinds[1:], strict=True))
        body.append(f"<tr>{first}{rest}</tr>")
    html = f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"
    return _scroll(html, label)


def _figure(document: ReportDocument, block: ChartBlock, *, is_named: bool) -> str:
    data = block.data
    title = "" if is_named else _element("h3", escape(data.title))
    notes = [n for n in (chart_subtitle(block), document.later(block)) if n]
    about = _element("p", escape(" · ".join(notes)), "quiet") if notes else ""
    parts = [_element("figcaption", title + about)] if title or about else []
    if data.type in (ChartType.TABLE, ChartType.LIST):
        parts.append(
            _table(data, data.title)
            if data.rows
            else _element("p", "No hay nada que listar.", "quiet")
        )
    elif is_drawable(data):
        label = chart_caption(block)
        sizes = ((HALF, ""),) if block.width == "half" else ((FULL, " large"), (HALF, " small"))
        for size, css in sizes:
            parts.append(_element("div", to_svg(plot(data, size), label=label), f"plot{css}"))
        table = _table(table_of(data), f"Datos: {data.title}")
        parts.append(f"<details><summary>Ver los datos</summary>{table}</details>")
    else:
        parts.append(_element("p", "Sin datos para este gráfico.", "quiet"))
    if data.notes:
        parts.append(_element("p", escape(" ".join(data.notes)), "quiet"))
    return _element("figure", "".join(parts))


def _is_half(block: Block) -> bool:
    return (
        isinstance(block, ChartBlock)
        and block.width == "half"
        and block.data.type not in (ChartType.TABLE, ChartType.LIST)
    )


def _blocks(document: ReportDocument, section: Section, *, is_first: bool) -> Iterable[str]:
    lead = is_first
    half: list[str] = []
    for block in section.blocks:
        if not _is_half(block) and half:
            yield _element("div", "".join(half), "pair")
            half = []
        match block:
            case StatementsBlock():
                yield _statements(document, block, lead=lead)
                lead = False
            case TextBlock():
                yield "".join(
                    _element("p", escape(t.strip())) for t in block.text.split("\n") if t.strip()
                )
            case KpisBlock():
                tiles = "".join(_tile(tile, block.currency) for tile in block.items)
                yield _element("dl", tiles, "kpis")
            case HealthBlock():
                alone = len(block.rows) == 1 and not document.is_portfolio
                yield _project_health(block) if alone else _portfolio_health(block)
            case ChartBlock() if _is_half(block):
                half.append(_figure(document, block, is_named=False))
            case ChartBlock():
                yield _figure(document, block, is_named=section.names(block))
    if half:
        yield _element("div", "".join(half), "pair")


def _header(document: ReportDocument) -> str:
    marks = "".join(_element("li", m) for m in document.marks)
    return _element(
        "header",
        _element("p", escape(document.workspace), "owner")
        + _element("h1", escape(document.title))
        + _element("p", escape(" · ".join(document.facts)), "facts")
        + (_element("ul", marks, "marks") if marks else ""),
    )


def _footer(document: ReportDocument) -> str:
    notes = "".join(_element("p", escape(n)) for n in document.notes)
    mark = to_svg(brand_mark(16, "ink-2"), decorative=True)
    return _element("footer", f'{notes}<p class="brand">{mark}Hecho con {APP_NAME}</p>')


def _sources(document: ReportDocument) -> str:
    if not document.sources:
        return ""
    items = "".join(f'<li id="fuente-{s.number}">{escape(s.text)}</li>' for s in document.sources)
    return (
        '<section aria-labelledby="fuentes"><h2 id="fuentes">Fuentes</h2>'
        f'<ol class="sources">{items}</ol></section>'
    )


def _sections(document: ReportDocument, sections: Sequence[Section]) -> Iterable[str]:
    for index, section in enumerate(sections):
        body = "".join(_blocks(document, section, is_first=index == 0))
        if section.heading:
            key = f"apartado-{index}"
            title = f'<h2 id="{key}">{escape(section.heading)}</h2>'
            yield f'<section aria-labelledby="{key}">{title}{body}</section>'
        else:
            yield f'<section aria-label="Resumen">{body}</section>'


def page(title: str, body: str) -> bytes:
    """Página completa con la tipografía y los colores del informe. `body` ya es HTML."""
    return (
        '<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'unsafe-inline'; font-src data:\">"
        f'<meta name="generator" content="{APP_NAME}"><title>{escape(title)}</title>'
        f"<style>{_style()}</style></head><body>{body}</body></html>"
    ).encode()


def render(document: ReportDocument) -> bytes:
    return page(
        document.title,
        f"<main>{_header(document)}{''.join(_sections(document, document.sections()))}"
        f"{_sources(document)}</main>{_footer(document)}",
    )
