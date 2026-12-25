"""Tablas de un informe: qué se escribe en cada celda y cuánto ocupa cada columna."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app import formatting as fmt
from app.charts.result import Cell, ChartData, Column
from app.reports.icons import TONES
from app.schemas.domain import HealthStatus

EMPTY = "–"
# Fondos suaves: el estado se lee en el texto, el color solo ayuda a localizarlo.
TINTS = {
    HealthStatus.GREEN: "DDF3E0",
    HealthStatus.YELLOW: "FEF0CC",
    HealthStatus.ORANGE: "FCE3D7",
    HealthStatus.RED: "F8D8D8",
    HealthStatus.UNKNOWN: "EEEEEE",
}


@dataclass(frozen=True, slots=True)
class TableCell:
    text: str
    # Forma y color del estado, si la columna es uno.
    status: HealthStatus | None = None
    # Color de los demás valores con tono propio.
    dot: str | None = None


@dataclass(frozen=True, slots=True)
class TableColumn:
    title: str
    # Los números se alinean a la derecha para compararlos de un vistazo.
    is_number: bool
    is_fixed: bool


@dataclass(frozen=True, slots=True)
class TableData:
    columns: list[TableColumn]
    rows: list[list[TableCell]]


def cell_text(cell: Cell, column: Column, currency: str) -> str:
    if cell.label is not None:
        return cell.label
    match cell.value:
        case None:
            return EMPTY
        case bool():
            return "Sí" if cell.value else "No"
        case str():
            if column.kind == "date":
                return fmt.short_date(dt.date.fromisoformat(cell.value))
            return cell.value
        case _:
            return fmt.quantity(float(cell.value), column.unit, currency)


def table_data(data: ChartData) -> TableData:
    columns = [
        TableColumn(c.label, c.kind == "number", c.kind in ("number", "date", "flag"))
        for c in data.columns
    ]
    rows = []
    for row in data.rows:
        cells = []
        for cell, column in zip(row, data.columns, strict=True):
            text = cell_text(cell, column, data.currency)
            status = TONES.get(cell.tone) if cell.tone else None
            cells.append(TableCell(text, status, cell.tone if cell.tone and not status else None))
        rows.append(cells)
    return TableData(columns, rows)


def fit_columns(
    table: TableData,
    total: float,
    measure: Callable[[str, bool], float],
    padding: float,
    *,
    icon: float,
) -> list[float]:
    """Reparte el ancho: cifras y fechas, lo justo; los textos se reparten el resto."""
    natural = []
    for index, column in enumerate(table.columns):
        widest = max(
            (
                measure(row[index].text, False)
                + (icon if row[index].status or row[index].dot else 0)
                for row in table.rows
            ),
            default=0,
        )
        # Un título largo se parte en dos líneas; su palabra más larga, no.
        words = column.title.split()
        title = max((measure(w, True) for w in words), default=0)
        if len(words) == 1 or widest == 0:
            title = max(title, measure(column.title, True) if len(words) < 3 else 0)
        natural.append(max(widest, title) + padding + 1)
    spare = total - sum(natural)
    if spare >= 0:
        # El sobrante se reparte en proporción: una sola columna con todo el hueco
        # separaría cada nombre de sus cifras.
        return [w * total / sum(natural) for w in natural]
    # No cabe: ceden las columnas de texto, empezando por la más ancha.
    minimum = 62.0 * total / 500
    while spare < -0.5:
        flexible = [
            i for i, c in enumerate(table.columns) if not c.is_fixed and natural[i] > minimum
        ]
        if not flexible:
            scale = total / sum(natural)
            return [w * scale for w in natural]
        widest_text = max(flexible, key=lambda i: natural[i])
        others = sorted((natural[i] for i in flexible if i != widest_text), reverse=True)
        floor = max(minimum, others[0] if others else minimum)
        cut = min(natural[widest_text] - floor, -spare) or min(-spare, 4.0)
        natural[widest_text] -= cut
        spare += cut
    return natural


def legend_statuses(statuses: Sequence[HealthStatus]) -> list[HealthStatus]:
    """Los que aparecen, de mejor a peor y con «sin datos» al final."""
    order = (
        HealthStatus.GREEN,
        HealthStatus.YELLOW,
        HealthStatus.ORANGE,
        HealthStatus.RED,
        HealthStatus.UNKNOWN,
    )
    return [s for s in order if s in statuses]
