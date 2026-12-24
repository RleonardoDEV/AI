"""Hojas de cálculo con el mismo aspecto en todas las exportaciones."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

_HEADER_FILL = PatternFill("solid", fgColor="1F2A37")
_HEADER_FONT = Font(bold=True, color="FFFFFF")

FORMATS = {
    "currency": "#,##0",
    "hours": "#,##0.0",
    "pct": '0.0" %"',
    "ratio": "0.00",
    "days": "0",
    "date": "dd/mm/yyyy",
}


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
    for index, column in enumerate(columns, start=1):
        cell = sheet.cell(row=top, column=index, value=column.title)
        cell.font, cell.fill = _HEADER_FONT, _HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        letter = get_column_letter(index)
        current = sheet.column_dimensions[letter].width
        sheet.column_dimensions[letter].width = max(column.width, current if top > 1 else 0)
    for offset, row in enumerate(rows, start=1):
        for index, (column, value) in enumerate(zip(columns, row, strict=True), start=1):
            cell = write_cell(sheet, top + offset, index, value, FORMATS.get(column.format, ""))
            if column.wrap:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    return top + len(rows) + 1
