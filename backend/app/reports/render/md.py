"""Informe en Markdown: para una wiki, un repositorio o un correo."""

from __future__ import annotations

import re

from app import formatting as fmt
from app.brand import APP_NAME
from app.charts.describe import table_of
from app.charts.spec import ChartType
from app.labels import DIMENSION, HEALTH
from app.reports.blocks import (
    Block,
    ChartBlock,
    HealthBlock,
    KpisBlock,
    StatementsBlock,
    TextBlock,
)
from app.reports.document import (
    ReportDocument,
    Section,
    chart_caption,
    digest,
    tag,
    tile_change,
)
from app.reports.render.tables import TableData, table_data

_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~])")


def _safe(text: str) -> str:
    """El texto es texto: un asterisco del título de una tarea no abre una negrita."""
    return _SPECIAL.sub(r"\\\1", " ".join(text.split()))


def _table(table: TableData) -> list[str]:
    head = "| " + " | ".join(_safe(c.title) for c in table.columns) + " |"
    rule = "| " + " | ".join("---:" if c.is_number else "---" for c in table.columns) + " |"
    rows = ["| " + " | ".join(_safe(c.text) for c in row) + " |" for row in table.rows]
    return [head, rule, *rows]


def _statements(document: ReportDocument, block: StatementsBlock) -> list[str]:
    lines = []
    for index, item in enumerate(block.items):
        notes = "".join(f"[^{n}]" for n in document.cited(block, item))
        mark = tag(item)
        text = _safe(item.text) + notes + (f" *({_safe(mark)})*" if mark else "")
        if index == 0:
            lines += [text, ""]
        elif document.is_next_step(block, index):
            lines.append(f"  - → {text}")
        else:
            lines.append(f"- {text}")
    return lines


def _kpis(block: KpisBlock) -> list[str]:
    lines = ["| Indicador | Valor | En la semana | Estado |", "| --- | ---: | ---: | --- |"]
    for tile in block.items:
        value = fmt.quantity(tile.value, tile.unit, block.currency)
        change = tile_change(tile, block.currency) or "–"
        status = HEALTH[tile.status] if tile.status else "–"
        lines.append(f"| {_safe(tile.name)} | {value} | {change} | {status} |")
    return lines


def _health(block: HealthBlock, *, is_portfolio: bool) -> list[str]:
    if not block.rows:
        return []
    if is_portfolio or len(block.rows) > 1:
        dimensions = [c.dimension for c in block.rows[0].dimensions]
        names = " | ".join(DIMENSION[d] for d in dimensions)
        lines = [
            f"| Proyecto | General | {names} |",
            "| --- | --- |" + " --- |" * len(dimensions),
        ]
        for row in block.rows:
            cells = " | ".join(HEALTH[c.status] for c in row.dimensions)
            lines.append(f"| {_safe(row.name)} | {HEALTH[row.overall]} | {cells} |")
        return lines
    summary = digest(block.rows[0])
    lines = [f"**Estado general: {HEALTH[block.rows[0].overall]}**", ""]
    lines += [f"- {name}: {HEALTH[s]}. {_safe(reason)}" for name, s, reason in summary.problems]
    if summary.good:
        lines.append(f"- En buen estado: {', '.join(summary.good)}")
    if summary.unknown:
        lines.append(f"- Sin datos: {', '.join(summary.unknown)}")
    return lines


def _chart(document: ReportDocument, section: Section, block: ChartBlock) -> list[str]:
    lines = [] if section.names(block) else [f"**{_safe(block.data.title)}**", ""]
    if block.data.is_empty:
        return [*lines, "Sin datos."]
    if block.data.type not in (ChartType.TABLE, ChartType.LIST):
        lines += [_safe(chart_caption(block)), ""]
    lines += _table(table_data(table_of(block.data)))
    notes = [*block.data.notes, *([later] if (later := document.later(block)) else [])]
    return [*lines, *(["", _safe(" ".join(notes))] if notes else [])]


def _block(document: ReportDocument, section: Section, block: Block) -> list[str]:
    match block:
        case StatementsBlock():
            return _statements(document, block)
        case TextBlock():
            return [_safe(p) + "\n" for p in block.text.split("\n") if p.strip()]
        case KpisBlock():
            return _kpis(block)
        case HealthBlock():
            return _health(block, is_portfolio=document.is_portfolio)
        case ChartBlock():
            return _chart(document, section, block)
        case _:
            return []


def render(document: ReportDocument) -> bytes:
    lines = [f"# {_safe(document.title)}", ""]
    lines += [_safe(" · ".join([document.workspace, *document.facts])), ""]
    if document.marks:
        lines += [f"**{' · '.join(document.marks)}**", ""]
    for section in document.sections():
        if section.heading:
            lines += [f"## {_safe(section.heading)}", ""]
        for block in section.blocks:
            lines += [*_block(document, section, block), ""]
    lines += ["---", "", *(f"{n}\n" for n in document.notes)]
    lines += [f"Hecho con {APP_NAME}.", ""]
    lines += [f"[^{s.number}]: {_safe(s.text)}" for s in document.sources]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip().encode() + b"\n"
