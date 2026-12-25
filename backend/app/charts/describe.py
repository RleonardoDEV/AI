"""Un gráfico contado en una frase.

Sirve de texto alternativo para quien no lo ve, de pie de figura en los informes y
de conclusión para el copiloto. Solo dice lo que está en los datos.
"""

from __future__ import annotations

from app import formatting as fmt
from app.charts.result import Axis, Cell, ChartData, Column, Series
from app.charts.spec import ChartType
from app.intelligence.grading import plural

# Elementos que se nombran. Del resto se dice cuántos son.
_NAMED = 3
Pairs = list[tuple[str, float]]


def _amount(data: ChartData, value: float | None, unit: str | None) -> str:
    return fmt.quantity(value, unit or "number", data.currency)


def _more(shown: list[str], total: int, one: str = "más", many: str = "más") -> str:
    """«A, B, C y 5 más»."""
    rest = total - len(shown)
    if rest <= 0:
        return fmt.join(shown)
    return f"{', '.join(shown)} y {rest} {one if rest == 1 else many}"


def _pairs(data: ChartData, series: Series) -> Pairs:
    return [
        (c.label, v) for c, v in zip(data.categories, series.values, strict=True) if v is not None
    ]


def _ranked(data: ChartData, pairs: Pairs) -> str:
    unit = data.y.unit if data.y else None
    pairs = [(label, value) for label, value in pairs if value != 0]
    if not pairs:
        return "todos los valores son cero"
    values = [v for _, v in pairs]
    if values != sorted(values):
        # Si el dibujo va de menos a más, lo que importa está arriba y se respeta su orden.
        pairs = sorted(pairs, key=lambda p: -abs(p[1]))
    shown = [f"{label} ({_amount(data, value, unit)})" for label, value in pairs[:_NAMED]]
    return _more(shown, len(pairs), "valor más", "valores más")


def _evolution(data: ChartData, series: Series, name: str) -> str | None:
    points = _pairs(data, series)
    if len(points) < 2:
        return None
    unit = data.y.unit if data.y else None
    (start, first), (end, last) = points[0], points[-1]
    before, now = _amount(data, first, unit), _amount(data, last, unit)
    if before == now:
        return f"{name}sigue en {now} entre {start} y {end}"
    verb = "sube" if last > first else "baja"
    return f"{name}{verb} {fmt.of(before)} ({start}) {fmt.to(now)} ({end})"


def _evolutions(data: ChartData) -> str | None:
    """Lo que más se ha movido, primero."""

    def moved(series: Series) -> float:
        points = _pairs(data, series)
        return abs(points[-1][1] - points[0][1]) if points else 0

    if len(data.series) == 1:
        return _evolution(data, data.series[0], "")
    ordered = sorted(data.series, key=moved, reverse=True)
    lines = [t for s in ordered if (t := _evolution(data, s, f"{s.label} "))]
    rest = len(lines) - _NAMED
    text = "; ".join(lines[:_NAMED])
    return f"{text}; y {plural(rest, 'serie', 'series')} más" if rest > 0 else text or None


def _over_time(data: ChartData, series: Series) -> str:
    """Un recuento por semanas o meses: el pico y lo último, no una clasificación de fechas."""
    points, unit = _pairs(data, series), data.y.unit if data.y else None
    if not any(v for _, v in points):
        return "todos los valores son cero"
    (peak, highest), (end, last) = max(points, key=lambda p: p[1]), points[-1]
    text = f"el máximo, {_amount(data, highest, unit)} ({peak})"
    return text if peak == end else f"{text}; lo último, {_amount(data, last, unit)} ({end})"


def _spread(data: ChartData, name: str, pairs: Pairs, unit: str | None) -> str | None:
    """«SPI de 0,71 (ERP) a 1,02 (ISO)»."""
    if not pairs:
        return None
    (low, least), (high, most) = min(pairs, key=lambda p: p[1]), max(pairs, key=lambda p: p[1])
    before, after = _amount(data, least, unit), _amount(data, most, unit)
    if before == after:
        return f"{name} {before}{' en todos' if len(pairs) > 1 else ''}"
    return f"{name} {fmt.of(before)} ({low}) {fmt.to(after)} ({high})"


def _compared(data: ChartData) -> str:
    unit = data.y.unit if data.y else None
    if data.is_level or unit in ("pct", "chance", "ratio", "points"):
        spread = [t for s in data.series if (t := _spread(data, s.label, _pairs(data, s), unit))]
        return "; ".join(spread[:_NAMED]) or "sin datos"
    totals = [
        (s.label, sum(v for v in s.values if v is not None)) for s in data.series if any(s.values)
    ]
    text = _more([f"{label} ({_amount(data, v, unit)})" for label, v in totals[:4]], len(totals))
    if not text:
        return "todos los valores son cero"
    if data.group is None and data.x is not None:
        # Varias medidas de lo mismo: además de los totales, dónde están o cómo va lo último.
        return f"{text}{_standout(data, data.x, unit)}"
    if data.group is None or data.x is None or data.x.kind == "time":
        return text
    # Con desglose, también quién reúne más, que es la barra más larga.
    whole = [
        (c.label, sum(s.values[i] or 0 for s in data.series)) for i, c in enumerate(data.categories)
    ]
    return f"{_ranked(data, whole)}. Por {fmt.lower_first(data.group.label)}: {text}"


def _standout(data: ChartData, x: Axis, unit: str | None) -> str:
    """«. Lo mayor, Equipo: 180.000 € y 172.000 €», con las medidas en el mismo orden."""
    shown = [s for s in data.series if any(s.values)]
    rows = [[s.values[i] or 0 for s in shown] for i in range(len(data.categories))]
    is_time = x.kind == "time"
    # Lo último es el último periodo con todo: del mes que viene hay presupuesto, pero no gasto.
    filled = [i for i, row in enumerate(rows) if (all(row) if is_time else any(row))]
    if len(filled) < 2:
        return ""
    chosen = filled[-1] if is_time else max(filled, key=lambda i: max(rows[i]))
    lead = "Lo último" if is_time else "Lo mayor"
    amounts = fmt.join([_amount(data, value, unit) for value in rows[chosen]])
    return f". {lead}, {data.categories[chosen].label}: {amounts}"


def _peak(data: ChartData) -> str:
    best: tuple[float, str, str] | None = None
    for series in data.series:
        for category, value in zip(data.categories, series.values, strict=True):
            if value is not None and (best is None or value > best[0]):
                best = (value, category.label, series.label)
    if best is None:
        return "sin datos"
    unit = data.y.unit if data.y else None
    # Contando elementos, uno en cada casilla no destaca ninguna.
    if unit in (None, "number", "count") and best[0] <= 1:
        cells = sum(1 for s in data.series for v in s.values if v)
        return f"{plural(cells, 'casilla', 'casillas')} con un solo elemento"
    where = [
        f"{fmt.lower_first(axis.label)}: {name}"
        for axis, name in ((data.group, best[2]), (data.x, best[1]))
        if axis
    ]
    return f"el máximo, {_amount(data, best[0], unit)} ({'; '.join(where)})"


def _cell(cell: Cell) -> str:
    return cell.label if cell.label is not None else str(cell.value)


def _listed(data: ChartData) -> str:
    """«Carga de saldos», «Integración bancaria» y 5 más."""
    keys = [c.key for c in data.columns]
    first = next((i for i, c in enumerate(data.columns) if c.kind == "text"), 0)
    title = keys.index("title") if "title" in keys else first
    names = [f"«{_cell(row[title])}»" for row in data.rows[:_NAMED]]
    return _more(names, max(data.row_count, len(data.rows)))


def _table(data: ChartData) -> str:
    """Los extremos de cada medida: «avance del 22 % (ISO) al 85 % (App)»."""
    lines = []
    for i, column in enumerate(data.columns):
        pairs = [
            (_cell(row[0]), float(row[i].value))  # type: ignore[arg-type]
            for row in data.rows
            if i and isinstance(row[i].value, int | float)
        ]
        if line := _spread(data, fmt.lower_first(column.label), pairs, column.unit):
            lines.append(line)
    return "; ".join(lines[:_NAMED]) or plural(len(data.rows), "fila", "filas")


def _scattered(data: ChartData) -> str:
    """Quién queda por debajo de las dos líneas de objetivo o, sin ellas, los extremos."""
    lines = {r.axis: r.value for r in data.references}
    if len(lines) == 2:
        low = [p.label for p in data.points if p.x < lines["x"] and p.y < lines["y"]]
        total = plural(len(data.points), "punto", "puntos")
        if not low:
            return f"{total}, y ninguno por debajo de los dos objetivos"
        verb = "queda" if len(low) == 1 else "quedan"
        return f"{total}; por debajo de los dos objetivos {verb} {_more(low[:_NAMED], len(low))}"
    parts = []
    for axis, pairs in (
        (data.x, [(p.label, p.x) for p in data.points]),
        (data.y, [(p.label, p.y) for p in data.points]),
    ):
        if axis and (line := _spread(data, fmt.lower_first(axis.label), pairs, axis.unit)):
            parts.append(line)
    return "; ".join(parts)


def describe_chart(data: ChartData) -> str:
    """«Tareas por fase: Desarrollo (12) y Pruebas (4)»."""
    if data.is_empty:
        return f"{data.title}: sin datos."
    is_time = data.x is not None and data.x.kind == "time"
    text: str | None = None
    match data.type:
        case ChartType.STAT if data.stat is not None:
            unit = data.y.unit if data.y else None
            text = _amount(data, data.stat.value, unit)
            if data.stat.delta:
                change = fmt.change(data.stat.delta, unit or "number", data.currency)
                text += f" ({change} respecto a la semana anterior)"
        case ChartType.LIST:
            text = _listed(data)
        case ChartType.TABLE:
            text = _table(data)
        case ChartType.SCATTER:
            text = _scattered(data)
        case ChartType.HEATMAP:
            text = _peak(data)
        case _ if is_time and (data.is_level or data.type in (ChartType.LINE, ChartType.AREA)):
            text = _evolutions(data)
        case _ if len(data.series) == 1:
            series = data.series[0]
            text = _over_time(data, series) if is_time else _ranked(data, _pairs(data, series))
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
