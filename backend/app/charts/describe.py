"""Un gráfico contado en una frase.

Sirve de texto alternativo para quien no lo ve, de pie de figura en los informes y
de conclusión para el copiloto. Solo dice lo que está en los datos.
"""

from __future__ import annotations

from app import formatting as fmt
from app.charts.result import Axis, Cell, ChartData, Column, Series
from app.charts.spec import ChartType
from app.intelligence.grading import plural


def _amount(data: ChartData, value: float | None, unit: str | None) -> str:
    return fmt.quantity(value, unit or "number", data.currency)


def _ranked(data: ChartData) -> str:
    unit = data.y.unit if data.y else None
    [series] = data.series[:1]
    pairs = [
        (c.label, v)
        for c, v in zip(data.categories, series.values, strict=True)
        if v is not None and v != 0
    ]
    if not pairs:
        return "todos los valores son cero"
    pairs.sort(key=lambda p: -abs(p[1]))
    shown = ", ".join(f"{label} ({_amount(data, value, unit)})" for label, value in pairs[:3])
    rest = len(pairs) - 3
    return shown + (f" y {plural(rest, 'valor', 'valores')} más" if rest > 0 else "")


def _evolution(data: ChartData, series: Series) -> str | None:
    points = [
        (c.label, v) for c, v in zip(data.categories, series.values, strict=True) if v is not None
    ]
    if len(points) < 2:
        return None
    unit = data.y.unit if data.y else None
    (start, first), (end, last) = points[0], points[-1]
    before, now = _amount(data, first, unit), _amount(data, last, unit)
    if before == now:
        return f"{series.label} sigue en {now} entre {start} y {end}"
    verb = "sube" if last > first else "baja"
    return f"{series.label} {verb} {fmt.of(before)} ({start}) {fmt.to(now)} ({end})"


def _compared(data: ChartData) -> str:
    unit = data.y.unit if data.y else None
    totals = [
        (s.label, sum(v for v in s.values if v is not None)) for s in data.series if any(s.values)
    ]
    if unit in ("pct", "chance", "ratio", "points") or not totals:
        return f"{len(data.series)} series en {plural(len(data.categories), 'grupo', 'grupos')}"
    return ", ".join(f"{label}: {_amount(data, total, unit)}" for label, total in totals[:4])


def _peak(data: ChartData) -> str:
    best: tuple[float, str, str] | None = None
    for series in data.series:
        for category, value in zip(data.categories, series.values, strict=True):
            if value is not None and (best is None or value > best[0]):
                best = (value, category.label, series.label)
    if best is None:
        return "sin datos"
    unit = data.y.unit if data.y else None
    rows, columns = (axis.label.lower() if axis else "" for axis in (data.group, data.x))
    link = "e" if columns.startswith(("i", "hi")) else "y"
    where = f"{rows} «{best[2]}» {link} {columns} «{best[1]}»"
    # Contando elementos, uno en cada casilla no destaca ninguna.
    if unit in (None, "number", "count") and best[0] <= 1:
        cells = sum(1 for s in data.series for v in s.values if v)
        return f"{plural(cells, 'casilla', 'casillas')} con un solo elemento"
    return f"el valor más alto, {_amount(data, best[0], unit)}, está en {where}"


def describe_chart(data: ChartData) -> str:
    """«Tareas por fase: Desarrollo (12), Pruebas (4)»."""
    if data.is_empty:
        return f"{data.title}: sin datos."
    text: str | None = None
    match data.type:
        case ChartType.STAT if data.stat is not None:
            unit = data.y.unit if data.y else None
            text = _amount(data, data.stat.value, unit)
            if data.stat.delta:
                change = fmt.change(data.stat.delta, unit or "number", data.currency)
                text += f" ({change} respecto a la semana anterior)"
        case ChartType.LIST | ChartType.TABLE:
            text = plural(len(data.rows), "fila", "filas")
        case ChartType.SCATTER:
            text = plural(len(data.points), "punto", "puntos")
        case ChartType.HEATMAP:
            text = _peak(data)
        case ChartType.LINE | ChartType.AREA if data.x is not None and data.x.kind == "time":
            lines = [t for s in data.series[:3] if (t := _evolution(data, s))]
            text = "; ".join(lines) or None
        case _ if len(data.series) == 1:
            text = _ranked(data)
        case _:
            text = _compared(data)
    return f"{data.title}: {text or plural(data.row_count, 'registro', 'registros')}."


def table_of(data: ChartData) -> ChartData:
    """Los mismos datos como tabla: la alternativa a cualquier gráfico."""
    if data.type in (ChartType.TABLE, ChartType.LIST):
        return data

    def number(axis: Axis | None, key: str, label: str) -> Column:
        return Column(key=key, label=label, kind="number", unit=(axis and axis.unit) or "number")

    if data.points:
        x, y = (axis.label if axis else "Valor" for axis in (data.x, data.y))
        columns = [
            Column(key="label", label="Elemento", kind="text"),
            number(data.x, "x", x),
            number(data.y, "y", y),
        ]
        rows = [[Cell(value=p.label), Cell(value=p.x), Cell(value=p.y)] for p in data.points]
    elif data.stat is not None:
        columns = [number(data.y, "value", data.title)]
        rows = [[Cell(value=data.stat.value)]]
    elif data.type is ChartType.HEATMAP:
        # Con la misma forma que el dibujo: cada serie es una fila.
        columns = [
            Column(key="series", label=data.group.label if data.group else "Grupo", kind="text"),
            *(number(data.y, c.key, c.label) for c in data.categories),
        ]
        rows = [[Cell(value=s.label), *(Cell(value=v) for v in s.values)] for s in data.series]
    else:
        first = data.x.label if data.x else "Grupo"
        only = data.y.label if data.y and len(data.series) == 1 else None
        columns = [
            Column(key="category", label=first, kind="text"),
            *(number(data.y, s.key, only or s.label) for s in data.series),
        ]
        rows = [
            [Cell(value=c.label), *(Cell(value=s.values[i]) for s in data.series)]
            for i, c in enumerate(data.categories)
        ]
    return data.model_copy(
        update={"type": ChartType.TABLE, "columns": columns, "rows": rows, "row_count": len(rows)}
    )


def compact_rows(data: ChartData, limit: int = 40) -> list[dict[str, object]]:
    """Los valores del gráfico en forma de tabla, para un modelo o para citarlos."""
    if data.stat is not None:
        return [{"value": data.stat.value, "previous": data.stat.previous}]
    if data.points:
        x, y = (axis.label if axis else "valor" for axis in (data.x, data.y))
        return [{"item": p.label, x: p.x, y: p.y} for p in data.points[:limit]]
    if data.rows:
        names = [c.label for c in data.columns]
        return [
            {
                name: cell.label if cell.label is not None else cell.value
                for name, cell in zip(names, row, strict=True)
            }
            for row in data.rows[:limit]
        ]
    return [
        {"group": category.label, **{s.label: s.values[i] for s in data.series}}
        for i, category in enumerate(data.categories[:limit])
    ]
