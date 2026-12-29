"""Hojas de cálculo con el mismo aspecto en todas las exportaciones."""

from __future__ import annotations

import datetime as dt
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app import formatting as fmt

_HEADER_FILL = PatternFill("solid", fgColor="1F2A37")
FONT = "Calibri"
_HEADER_FONT = Font(name=FONT, bold=True, color="FFFFFF")

FORMATS = {
    "currency": "#,##0",
    "hours": "#,##0.0",
    "pct": '0.0" %"',
    # Una simulación nunca da algo por seguro: ver `formatting.chance`. Sin el signo «<»: la
    # librería de PowerPoint mete el formato en el XML tal cual.
    "chance": '[>=99.5]"más del 99 %";[>=0.5]0" %";"menos del 1 %"',
    "points": "0.0",
    "count": "#,##0",
    "ratio": "0.00",
    "days": "0",
    "date": "dd/mm/yyyy",
}


# Fechas de un eje, con los meses en español en cualquier ordenador.
DAY_FORMAT, MONTH_FORMAT = "[$-C0A]d mmm", "[$-C0A]mmm yyyy"


def number_format_of(unit: str, currency: str) -> str:
    """Formato de Excel (y de los gráficos de PowerPoint) para una unidad."""
    if unit == "currency":
        return f'#,##0 "{_symbol(currency)}"'
    return FORMATS.get(unit, "General")


def axis_format_of(unit: str, currency: str) -> str:
    """Formato de las marcas de un eje: abreviado y sin decimales que no aportan."""
    match unit:
        case "currency":
            symbol = _symbol(currency)
            millions = "M" if symbol == "€" else "M "
            return (
                f'[>=1000000]0.0,," {millions}{symbol}";[>=10000]0," mil {symbol}";#,##0 "{symbol}"'
            )
        case "pct" | "chance":
            return 'General" %"'
        case "hours":
            return "#,##0"
        case _:
            return FORMATS.get(unit, "General")


def _symbol(currency: str) -> str:
    return fmt.money(0, currency).split(fmt.NBSP)[-1]


@dataclass(frozen=True, slots=True)
class Column:
    title: str
    width: float = 16
    # Clave de FORMATS. Vacío = tal cual.
    format: str = ""
    wrap: bool = False


def write_cell(sheet: Worksheet, row: int, column: int, value: Any, number_format: str = "") -> Any:
    cell = sheet.cell(row=row, column=column, value=value)
    if isinstance(value, str) and value.startswith("="):
        # Un título que empieza por "=" es texto, no una fórmula que ejecutar.
        cell.data_type = "s"
    if number_format:
        cell.number_format = number_format
    elif isinstance(value, dt.date):
        cell.number_format = FORMATS["date"]
    return cell


def write_table(
    sheet: Worksheet, columns: Sequence[Column], rows: Sequence[Sequence[Any]], *, top: int = 1
) -> int:
    """Escribe cabecera y filas. Devuelve la primera fila libre."""
    # Excel no calcula al abrir el alto de una cabecera partida en varias líneas. Se parte por
    # palabras: «Tareas abiertas vencidas» necesita tres aunque por letras cupiera en dos.
    lines = max((len(textwrap.wrap(c.title, max(1, int(c.width) - 2))) for c in columns), default=1)
    sheet.row_dimensions[top].height = 15 * max(lines, 1) + 3
    # Con textos de varias líneas, todo se alinea por arriba.
    vertical = "top" if any(c.wrap for c in columns) else "bottom"
    for index, column in enumerate(columns, start=1):
        values = [row[index - 1] for row in rows]
        known = [v for v in values if v is not None]
        is_number = bool(known) and all(isinstance(v, int | float | dt.date) for v in known)
        # Un margen a la derecha separa las cifras del texto de la columna siguiente.
        side = {"horizontal": "right", "indent": 1} if is_number else {}
        cell = sheet.cell(row=top, column=index, value=column.title)
        cell.font, cell.fill = _HEADER_FONT, _HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True, **side)
        letter = get_column_letter(index)
        current = sheet.column_dimensions[letter].width
        sheet.column_dimensions[letter].width = max(column.width, current if top > 1 else 0)
        for offset, value in enumerate(values, start=1):
            cell = write_cell(sheet, top + offset, index, value, FORMATS.get(column.format, ""))
            cell.alignment = Alignment(vertical=vertical, wrap_text=column.wrap, **side)
    return top + len(rows) + 1
