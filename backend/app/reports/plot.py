"""De los datos de un gráfico a su dibujo.

Un solo eje de valores, barras finas que nacen de una base recta, rejilla discreta y
cifras escritas donde caben. El color identifica; el texto nunca lo lleva.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from app import formatting as fmt
from app.charts.result import Category, ChartData, Reference, Series
from app.charts.spec import ChartType
from app.reports.scene import Area, Box, Dot, Label, Line, Scene
from app.reports.theme import FIGURES, HEAT_STEPS, STRONG, TEXT, shorten, text_width

FULL, HALF = 720.0, 350.0
_SIZE = 12.0
_MAX_BAR = 24.0
_GAP = 2.0


# ── Escalas ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class Scale:
    """De un valor a su posición."""

    low: float
    high: float
    start: float
    end: float
    ticks: tuple[float, ...]

    def __call__(self, value: float) -> float:
        span = (self.high - self.low) or 1
        return self.start + (value - self.low) / span * (self.end - self.start)


def nice_step(span: float, count: int) -> float:
    raw = span / max(count, 1)
    power = 10.0 ** math.floor(math.log10(raw))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * power * 1.0001:
            return float(factor * power)
    return 10.0 * power


def _is_exact(value: float, unit: str | None) -> bool:
    """Si una marca se puede escribir tal cual: «23 mil» para 22.500 dice lo que no es."""
    size = abs(value)
    if size >= 10_000 and unit in ("currency", "hours", "count", "number", None):
        finest = 100_000.0 if size >= 1_000_000 else 1000.0
    else:
        finest = {"ratio": 0.01, "pct": 0.1, "points": 0.1, "number": 0.1}.get(unit or "number", 1)
    return abs(value / finest - round(value / finest)) < 1e-6


def value_scale(
    values: Sequence[float],
    start: float,
    end: float,
    *,
    zero: bool,
    count: int = 4,
    unit: str | None = None,
) -> Scale:
    """Marcas redondas. Las barras parten siempre de cero; una línea, solo si le conviene."""
    low, high = min(values), max(values)
    if zero or (low >= 0 and low < 0.4 * high):
        low, high = min(low, 0.0), max(high, 0.0)
    if low == high:
        low, high = (0.0, high or 1.0) if zero or high >= 0 else (low, 0.0)
        if low == high:
            low, high = low - 1, high + 1
    step = nice_step(high - low, count)
    while True:
        first, last = math.floor(low / step + 1e-9) * step, math.ceil(high / step - 1e-9) * step
        if unit in ("pct", "chance") and max(values) <= 100:
            last = min(last, 100.0)
        marks = round((last - first) / step + 1e-6)
        ticks = tuple(round(first + step * i, 10) for i in range(marks + 1))
        if all(_is_exact(tick, unit) for tick in ticks):
            return Scale(first, last, start, end, ticks)
        step = nice_step(step * 1.01, 1)


def tick_text(value: float, unit: str | None, currency: str) -> str:
    """Marca de un eje. El 0 y el 100 % de una escala no afirman nada."""
    return fmt.compact(value, "pct" if unit == "chance" else unit or "number", currency)


def value_text(value: float, unit: str | None, currency: str) -> str:
    """Cifra escrita junto a un dato."""
    return fmt.compact(value, unit or "number", currency)


# ── Color ───────────────────────────────────────────────────────────────────
def series_color(series: Series, index: int) -> str:
    if series.tone:
        return series.tone
    return f"series-{(series.slot if series.slot is not None else index) % 8}"


def category_color(category: Category, fallback: str) -> str:
    if category.tone:
        return category.tone
    return f"series-{category.slot % 8}" if category.slot is not None else fallback


# ── Piezas ──────────────────────────────────────────────────────────────────
def _legend(
    scene: Scene, entries: Sequence[tuple[str, str]], width: float, *, as_line: bool = False
) -> float:
    """Dibuja la leyenda arriba y devuelve lo que ocupa."""
    x, y = 0.0, 10.0
    for color, text in entries:
        text = shorten(text, width - 24, _SIZE)
        needed = 16 + text_width(text, _SIZE) + 16
        if x > 0 and x + needed - 16 > width:
            x, y = 0.0, y + 18
        if as_line:
            scene.add(Line(((x, y - 4), (x + 11, y - 4)), color, 2.5))
        else:
            scene.add(Box(x, y - 9, 10, 10, color, 2.5))
        scene.add(Label(x + 16, y, text, _SIZE, "ink-2"))
        x += needed
    return y + 12


def _bar(x: float, y: float, w: float, h: float, fill: str, end: str) -> Box:
    """Barra redondeada solo por el extremo del dato."""
    corners = {
        "top": (True, True, False, False),
        "bottom": (False, False, True, True),
        "right": (False, True, True, False),
        "left": (True, False, False, True),
        "none": (False, False, False, False),
    }[end]
    radius = min(
        4.0, w / 2 if end in ("top", "bottom") else w, h / 2 if end in ("left", "right") else h
    )
    return Box(x, y, w, h, fill, max(radius, 0), corners)


def _x_labels(
    scene: Scene, categories: Sequence[Category], centers: Sequence[float], band: float, y: float
) -> None:
    """Rótulos del eje horizontal: todos si caben; si no, uno de cada tantos."""
    if not categories:
        return
    widest = max(text_width(c.label, _SIZE) for c in categories)
    is_time = categories[0].date is not None
    if not is_time and len(categories) * 40 <= centers[-1] - centers[0] + band + 40:
        # Nombres: se recortan antes que saltarse alguno.
        for category, center in zip(categories, centers, strict=True):
            scene.add(Label(center, y, shorten(category.label, band - 6, _SIZE), anchor="middle"))
        return
    step = max(1, math.ceil((widest + 14) / band)) if band else 1
    # Se cuenta desde el final: lo más reciente es lo que más importa.
    free = math.inf
    for index in range(len(categories) - 1, -1, -step):
        x = min(max(centers[index], widest / 2 if index else 0), scene.width - widest / 2)
        half = text_width(categories[index].label, _SIZE) / 2
        # Dos fechas pueden caer más juntas que el resto.
        if x + half > free:
            continue
        free = x - half - 6
        scene.add(Label(x, y, categories[index].label, anchor="middle"))


def spread(categories: Sequence[Category], left: float, right: float) -> list[float]:
    """Dónde cae cada punto. Las fechas, según los días que hay entre ellas.

    Lo demás, a pasos iguales, y un solo punto, en el centro.
    """
    count = len(categories)
    if count < 2:
        return [(left + right) / 2] * count
    days = [c.date.toordinal() for c in categories if c.date]
    if len(days) < count or any(b <= a for a, b in pairwise(days)):
        days = list(range(count))
    return [left + (right - left) * (d - days[0]) / (days[-1] - days[0]) for d in days]


def _half_label(categories: Sequence[Category]) -> float:
    return text_width(categories[-1].label, _SIZE) / 2 if categories else 0.0


def _grid(
    scene: Scene, scale: Scale, left: float, right: float, unit: str | None, currency: str
) -> None:
    for tick in scale.ticks:
        y = scale(tick)
        is_base = tick == 0
        scene.add(Line(((left, y), (right, y)), "axis" if is_base else "grid", 1))
        scene.add(
            Label(left - 8, y + 4, tick_text(tick, unit, currency), anchor="end", face=FIGURES)
        )


def _levels(data: ChartData, scale: Scale) -> list[Reference]:
    return [r for r in data.references if r.axis == "y" and scale.low <= r.value <= scale.high]


def _references(scene: Scene, data: ChartData, scale: Scale, left: float, right: float) -> None:
    for reference in _levels(data, scale):
        y = scale(reference.value)
        scene.add(Line(((left, y), (right, y)), "ink-2", 1.5, (4, 3)))
        scene.add(Label(right, y - 5, reference.label, 11, "ink-2", "end"))


def value_height(y: float, lines: Sequence[float], bottom: float) -> float:
    """A qué altura se escribe el último valor: sobre su punto, o debajo si lo tacha un objetivo.

    El valor ocupa 9 puntos; cada línea, además del trazo, los 14 de encima, donde va su rótulo.
    """

    def is_free(at: float) -> bool:
        return all(line + 2 < at - 9 or line - 14 > at for line in lines)

    above, below = y - 10, y + 19
    return below if not is_free(above) and is_free(below) and below <= bottom - 2 else above


def _numbers(series: Sequence[Series]) -> list[float]:
    return [v for s in series for v in s.values if v is not None]


def _with_references(values: list[float], data: ChartData) -> list[float]:
    """La línea de objetivo debe verse, salvo que aplaste los datos."""
    top = max((abs(v) for v in values), default=0)
    wanted = [
        r.value
        for r in data.references
        if r.axis == "y" and (r.is_key or abs(r.value) <= 2.5 * top)
    ]
    return values + wanted


def _stacks(series: Sequence[Series], index: int) -> list[tuple[int, float, float]]:
    """(serie, desde, hasta) de cada tramo apilado, con los negativos hacia abajo."""
    up = down = 0.0
    result = []
    for position, item in enumerate(series):
        value = item.values[index] or 0
        if value > 0:
            result.append((position, up, up + value))
            up += value
        elif value < 0:
            result.append((position, down, down + value))
            down += value
    return result


# ── Barras ──────────────────────────────────────────────────────────────────
def _vertical_bars(data: ChartData, width: float) -> Scene:
    scene = Scene(width, 0)
    unit = data.y.unit if data.y else None
    colors = [series_color(s, i) for i, s in enumerate(data.series)]
    top = 4.0
    if len(data.series) > 1:
        top = _legend(scene, list(zip(colors, (s.label for s in data.series), strict=True)), width)
    count = len(data.categories)
    if data.stacked:
        totals = [_stacks(data.series, i) for i in range(count)]
        values = [edge for stack in totals for _, a, b in stack for edge in (a, b)] or [0.0]
    else:
        values = _numbers(data.series) or [0.0]
    labelled = len(data.series) == 1 and count <= (10 if width > 400 else 6)
    height = 210.0 if width > 400 else 190.0
    head = 16.0 if labelled else 6.0
    scale = value_scale(
        _with_references(values, data), top + height, top + head, zero=True, unit=unit
    )
    left = (
        max(text_width(tick_text(t, unit, data.currency), _SIZE, FIGURES) for t in scale.ticks) + 10
    )
    _grid(scene, scale, left, width, unit, data.currency)
    band = (width - left) / max(count, 1)
    centers = [left + band * (i + 0.5) for i in range(count)]
    base = scale(0)
    if data.stacked:
        thick = min(_MAX_BAR, band * 0.66)
        for center, stack in zip(centers, totals, strict=True):
            for place, (index, a, b) in enumerate(stack):
                y1, y2 = scale(a), scale(b)
                is_last = place == len(stack) - 1
                h = abs(y1 - y2) - (0 if is_last else _GAP)
                if h > 0.4:
                    end = ("top" if b > 0 else "bottom") if is_last else "none"
                    y = min(y1, y2) + (0 if is_last else _GAP)
                    scene.add(_bar(center - thick / 2, y, thick, h, colors[index], end))
    else:
        many = len(data.series)
        thick = min(_MAX_BAR, (band * 0.74 - _GAP * (many - 1)) / many)
        start = -(thick * many + _GAP * (many - 1)) / 2
        for index, series in enumerate(data.series):
            for slot, value in enumerate(series.values):
                if value is None or value == 0:
                    continue
                x = centers[slot] + start + index * (thick + _GAP)
                y = scale(value)
                color = category_color(data.categories[slot], colors[index])
                end = "top" if value > 0 else "bottom"
                scene.add(_bar(x, min(y, base), thick, abs(base - y), color, end))
                if labelled:
                    text = value_text(value, unit, data.currency)
                    at = y - 5 if value > 0 else y + 13
                    scene.add(Label(centers[slot], at, text, _SIZE, "ink", "middle", STRONG))
    _references(scene, data, scale, left, width)
    _x_labels(scene, data.categories, centers, band, top + height + 18)
    scene.height = top + height + 24
    return scene


def _horizontal_bars(data: ChartData, width: float) -> Scene:
    scene = Scene(width, 0)
    unit = data.y.unit if data.y else None
    colors = [series_color(s, i) for i, s in enumerate(data.series)]
    many = 1 if data.stacked else len(data.series)
    top = 0.0
    if len(data.series) > 1:
        top = _legend(scene, list(zip(colors, (s.label for s in data.series), strict=True)), width)
    thick = {1: 18.0, 2: 12.0, 3: 9.0}.get(many, 7.0)
    row = thick * many + _GAP * (many - 1) + 12
    limit = width * (0.36 if width > 400 else 0.42)
    names = [shorten(c.label, limit, _SIZE) for c in data.categories]
    left = max((text_width(n, _SIZE) for n in names), default=0) + 10
    if data.stacked:
        stacks = [_stacks(data.series, i) for i in range(len(data.categories))]
        values = [edge for stack in stacks for _, a, b in stack for edge in (a, b)] or [0.0]
        texts = [
            value_text(sum(s.values[i] or 0 for s in data.series), unit, data.currency)
            for i in range(len(data.categories))
        ]
    else:
        values = _numbers(data.series) or [0.0]
        texts = [value_text(v, unit, data.currency) for v in values]
    room = max(text_width(t, _SIZE, STRONG) for t in texts) + 8
    low, high = min(*values, 0.0), max(*values, 0.0)
    if low == high:
        high = 1.0
    # Con cada barra rotulada, el eje sobra.
    scale = Scale(low, high, left + (room if low < 0 else 0), width - room, ())
    base = scale(0)
    for index, name in enumerate(names):
        y = top + index * row + 4
        middle = y + (row - 12) / 2
        scene.add(Label(left - 10, middle + 4, name, _SIZE, "ink", "end"))
        if data.stacked:
            stack = stacks[index]
            for place, (serie, a, b) in enumerate(stack):
                x1, x2 = sorted((scale(a), scale(b)))
                is_last = place == len(stack) - 1
                w = x2 - x1 - (0 if is_last else _GAP)
                if w > 0.4:
                    end = "right" if is_last and b > 0 else "none"
                    scene.add(_bar(x1, y, w, thick, colors[serie], end))
            if stack:
                end_x = max(scale(b) for _, _, b in stack)
                scene.add(Label(end_x + 6, middle + 4, texts[index], _SIZE, "ink", face=STRONG))
            continue
        for serie, series in enumerate(data.series):
            value = series.values[index]
            if value is None:
                if serie == 0 and all(s.values[index] is None for s in data.series):
                    scene.add(Label(base + 6, middle + 4, "sin datos", _SIZE))
                continue
            at = y + serie * (thick + _GAP)
            x = scale(value)
            color = category_color(data.categories[index], colors[serie])
            if value:
                end = "right" if value > 0 else "left"
                scene.add(_bar(min(x, base), at, abs(x - base), thick, color, end))
            text = value_text(value, unit, data.currency)
            size = _SIZE if many < 3 else 10.0
            side = "start" if value >= 0 else "end"
            scene.add(
                Label(
                    x + (6 if value >= 0 else -6),
                    at + thick / 2 + size * 0.34,
                    text,
                    size,
                    "ink",
                    side,  # type: ignore[arg-type]
                    STRONG if many == 1 else TEXT,
                )
            )
    bottom = top + len(names) * row
    scene.add(Line(((base, top), (base, bottom)), "axis", 1))
    scene.height = bottom + 4
    return scene


# ── Líneas y áreas ──────────────────────────────────────────────────────────
def _runs(points: Sequence[tuple[float, float | None]]) -> list[list[tuple[float, float]]]:
    """Tramos seguidos: donde falta un dato la línea se corta, no se inventa."""
    result: list[list[tuple[float, float]]] = [[]]
    for x, y in points:
        if y is None:
            result.append([])
        else:
            result[-1].append((x, y))
    return [r for r in result if r]


def _end_labels(
    ends: list[tuple[float, float, str, str]], limit: float, top: float, bottom: float
) -> list[tuple[float, float, float, str, str]] | None:
    """Nombre de cada serie junto a su último punto, o None si no caben sin pisarse."""
    if len(ends) > 5:
        return None
    ends = sorted(ends, key=lambda e: e[1])
    placed: list[tuple[float, float, float, str, str]] = []
    for x, y, color, text in ends:
        at = max(y, placed[-1][1] + 15 if placed else top)
        placed.append((x, at, y, color, text))
    if placed and placed[-1][1] > bottom:
        return None
    if any(abs(at - y) > 12 for _, at, y, _, _ in placed):
        return None
    if any(text_width(text, _SIZE) > limit for *_, text in placed):
        return None
    return placed


def _lines(data: ChartData, width: float) -> Scene:
    scene = Scene(width, 0)
    unit = data.y.unit if data.y else None
    is_area = data.type is ChartType.AREA
    # Con una sola línea se rotula su último valor, encima del punto.
    head = 22.0 if len(data.series) == 1 else 8.0
    colors = [series_color(s, i) for i, s in enumerate(data.series)]
    height = 210.0 if width > 400 else 170.0
    count = len(data.categories)
    if data.stacked and is_area:
        layers = [
            [sum(s.values[i] or 0 for s in data.series[: k + 1]) for i in range(count)]
            for k in range(len(data.series))
        ]
        values = [v for layer in layers for v in layer] or [0.0]
    else:
        layers = []
        values = _numbers(data.series) or [0.0]

    def layout(top: float, right: float) -> tuple[Scale, float, list[float], float]:
        scale = value_scale(
            _with_references(values, data), top + height, top + head, zero=is_area, unit=unit
        )
        ticks = (tick_text(t, unit, data.currency) for t in scale.ticks)
        left = max(text_width(t, _SIZE, FIGURES) for t in ticks) + 10
        band = (right - left) / max(count - 1, 1)
        return scale, left, spread(data.categories, left, right), band

    limit = 130.0 if width > 400 else 84.0
    named = None
    if len(data.series) > 1 and not data.stacked:
        room = max(text_width(s.label, _SIZE) for s in data.series) + 14
        if room <= limit:
            scale, _, xs, _ = layout(4, width - room)
            ends = [
                (xs[i], scale(v), colors[k], s.label)
                for k, s in enumerate(data.series)
                for i, v in [_last(s)]
                if v is not None
            ]
            named = _end_labels(ends, limit, 14, 4 + height)
    top, right = 4.0, width - max(6.0, _half_label(data.categories))
    if named is not None:
        right = width - max(text_width(s.label, _SIZE) for s in data.series) - 14
    elif len(data.series) > 1:
        entries = list(zip(colors, (s.label for s in data.series), strict=True))
        top = _legend(scene, entries, width, as_line=not is_area)
    scale, left, xs, band = layout(top, right)
    _grid(scene, scale, left, right, unit, data.currency)
    base = scale(max(scale.low, 0))
    if layers:
        floor = [base] * count
        for k, layer in enumerate(layers):
            ceiling = [scale(v) for v in layer]
            outline = [*zip(xs, ceiling, strict=True), *reversed(list(zip(xs, floor, strict=True)))]
            scene.add(Area(tuple(outline), colors[k]))
            scene.add(Line(tuple(zip(xs, ceiling, strict=True)), "surface", 2))
            floor = ceiling
    else:
        for k, series in enumerate(data.series):
            points = [
                (x, scale(v) if v is not None else None)
                for x, v in zip(xs, series.values, strict=True)
            ]
            for run in _runs(points):
                if is_area and len(run) > 1:
                    outline = [*run, (run[-1][0], base), (run[0][0], base)]
                    scene.add(Area(tuple(outline), colors[k], 0.12))
                if len(run) > 1:
                    scene.add(Line(tuple(run), colors[k], 2))
                else:
                    scene.add(Dot(*run[0], 3, colors[k]))
        for k, series in enumerate(data.series):
            index, value = _last(series)
            if value is None:
                continue
            x, y = xs[index], scale(value)
            scene.add(Dot(x, y, 4, colors[k], 2))
            if len(data.series) == 1:
                text = value_text(value, unit, data.currency)
                half = text_width(text, _SIZE, STRONG) / 2
                at = value_height(y, [scale(r.value) for r in _levels(data, scale)], top + height)
                scene.add(Label(min(x, width - half), at, text, _SIZE, "ink", "middle", STRONG))
    for x, at, _, _, text in named or ():
        scene.add(Label(x + 9, at + 4, text, _SIZE, "ink"))
    _references(scene, data, scale, left, right)
    _x_labels(scene, data.categories, xs, band, top + height + 18)
    scene.height = top + height + 24
    return scene


def _last(series: Series) -> tuple[int, float | None]:
    for index in range(len(series.values) - 1, -1, -1):
        if series.values[index] is not None:
            return index, series.values[index]
    return 0, None


# ── Partes de un todo ───────────────────────────────────────────────────────
def _share(data: ChartData, width: float) -> Scene:
    scene = Scene(width, 0)
    unit = data.y.unit if data.y else None
    [series] = data.series[:1]
    parts = [
        (category, value, category_color(category, f"series-{i % 8}"))
        for i, (category, value) in enumerate(zip(data.categories, series.values, strict=True))
        if value
    ]
    total = sum(value for _, value, _ in parts) or 1
    x, usable = 0.0, width - _GAP * max(len(parts) - 1, 0)
    for index, (_, value, color) in enumerate(parts):
        w = usable * value / total
        corners = (index == 0, index == len(parts) - 1, index == len(parts) - 1, index == 0)
        scene.add(Box(x, 0, w, 28, color, min(4, w / 2), corners))
        text = fmt.quantity(round(100 * value / total), "pct")
        if text_width(text, _SIZE, STRONG) + 12 <= w:
            scene.add(Label(x + w / 2, 18.5, text, _SIZE, f"on-{color}", "middle", STRONG))
        x += w + _GAP
    columns = max(1, min(3, int(width // 210)))
    each = width / columns
    for index, (category, value, color) in enumerate(parts):
        left, y = each * (index % columns), 50 + 20 * (index // columns)
        amount = value_text(value, unit, data.currency)
        room = each - 32 - text_width(amount, _SIZE, STRONG)
        name = shorten(category.label, room, _SIZE)
        scene.add(Box(left, y - 9, 10, 10, color, 2.5))
        scene.add(Label(left + 16, y, name, _SIZE, "ink-2"))
        scene.add(Label(left + 22 + text_width(name, _SIZE), y, amount, _SIZE, "ink", face=STRONG))
    scene.height = 50 + 20 * ((len(parts) - 1) // columns) + 6
    return scene


# ── Mapa de calor ───────────────────────────────────────────────────────────
def heat_color(value: float, top: float) -> str:
    last = HEAT_STEPS - 1
    return f"heat-{min(last, int(value / top * last + 0.5)) if top else 0}"


def _heatmap(data: ChartData, width: float) -> Scene:
    scene = Scene(width, 0)
    unit = data.y.unit if data.y else None
    rows = [shorten(s.label, width * 0.3, _SIZE) for s in data.series]
    left = max((text_width(r, _SIZE) for r in rows), default=0) + 10
    is_small = len(data.categories) <= 4 and len(rows) <= 4
    top = 20.0
    cell_h = 46.0 if is_small else 26.0
    cell_w = min((width - left) / max(len(data.categories), 1), 150.0 if is_small else 120.0)
    row_title = f"{data.group.label} ↓" if data.group else ""
    scene.add(Label(0, 10, row_title, 11))
    if data.x:
        at = max(left, text_width(row_title, 11) + 14)
        scene.add(Label(at, 10, f"{data.x.label} →", 11))
    peak = max((v for v in _numbers(data.series)), default=0)
    if unit == "count":
        # Un solo elemento no puede verse como el máximo de la escala.
        peak = max(peak, 4)
    for r, series in enumerate(data.series):
        y = top + r * cell_h
        scene.add(Label(left - 10, y + cell_h / 2 + 4, rows[r], _SIZE, "ink", "end"))
        for c, value in enumerate(series.values):
            x = left + c * cell_w
            fill = heat_color(value, peak) if value else "sunken"
            scene.add(Box(x, y, cell_w - _GAP, cell_h - _GAP, fill, 3))
            if value:
                text = (
                    fmt.number(value)
                    if unit in ("hours", "count")
                    else value_text(value, unit, data.currency)
                )
                if text_width(text, _SIZE, STRONG) <= cell_w - 6:
                    middle = (x + (cell_w - _GAP) / 2, y + (cell_h - _GAP) / 2 + 4)
                    scene.add(Label(*middle, text, _SIZE, f"on-{fill}", "middle", STRONG))
    bottom = top + len(rows) * cell_h
    centers = [left + cell_w * (i + 0.5) for i in range(len(data.categories))]
    _x_labels(scene, data.categories, centers, cell_w, bottom + 14)
    scene.height = bottom + 20
    return scene


# ── Dispersión ──────────────────────────────────────────────────────────────
def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _free_spot(
    x: float,
    y: float,
    w: float,
    limits: tuple[float, float, float],
    taken: Sequence[tuple[float, float, float, float]],
) -> tuple[float, float] | None:
    """Sitio para el nombre de un punto: derecha, izquierda, encima o debajo."""
    left, top, right = limits
    for px, py in ((x + 10, y + 4), (x - 10 - w, y + 4), (x - w / 2, y - 11), (x - w / 2, y + 20)):
        box = (px, py - 10, px + w, py + 3)
        inside = box[0] >= left and box[2] <= right and box[1] >= top
        if inside and not any(_overlaps(box, other) for other in taken):
            return px, py
    return None


def _scatter(data: ChartData, width: float) -> Scene:
    scene = Scene(width, 0)
    x_unit, y_unit = (axis.unit if axis else None for axis in (data.x, data.y))
    top, height = 22.0, 250.0 if width > 400 else 200.0
    xs = [p.x for p in data.points] + [r.value for r in data.references if r.axis == "x"]
    ys = [p.y for p in data.points] + [r.value for r in data.references if r.axis == "y"]
    vertical = value_scale(ys, top + height, top, zero=False, unit=y_unit)
    ticks = [tick_text(t, y_unit, data.currency) for t in vertical.ticks]
    left = max(text_width(t, _SIZE, FIGURES) for t in ticks) + 10
    horizontal = value_scale(xs, left + 8, width - 12, zero=False, unit=x_unit)
    _grid(scene, vertical, left, width, y_unit, data.currency)
    for tick in horizontal.ticks:
        text = tick_text(tick, x_unit, data.currency)
        scene.add(Label(horizontal(tick), top + height + 18, text, anchor="middle", face=FIGURES))
    for reference in data.references:
        at = horizontal(reference.value) if reference.axis == "x" else vertical(reference.value)
        ends = (
            ((at, top), (at, top + height)) if reference.axis == "x" else ((left, at), (width, at))
        )
        scene.add(Line(ends, "ink-2", 1.5, (4, 3)))
    if data.y:
        scene.add(Label(0, 10, data.y.label, 11))
    if data.x:
        scene.add(Label(width, top + height + 36, data.x.label, 11, anchor="end"))
    spots = [(horizontal(p.x), vertical(p.y), p.label) for p in data.points]
    taken = [(x - 7, y - 7, x + 7, y + 7) for x, y, _ in spots]
    rules = [
        (horizontal(r.value) - 2, top, horizontal(r.value) + 2, top + height)
        if r.axis == "x"
        else (left, vertical(r.value) - 2, width, vertical(r.value) + 2)
        for r in data.references
    ]
    for x, y, _ in spots:
        scene.add(Dot(x, y, 5, "series-0", 2))
    for x, y, label in spots:
        text = shorten(label, 150, _SIZE)
        w = text_width(text, _SIZE)
        spot = _free_spot(x, y, w, (left, top - 8, width), [*taken, *rules]) or _free_spot(
            x, y, w, (left, top - 8, width), taken
        )
        if spot is not None:
            scene.add(Label(*spot, text, _SIZE, "ink"))
            taken.append((spot[0], spot[1] - 10, spot[0] + w, spot[1] + 3))
    scene.height = top + height + 42
    return scene


# ── Entrada ─────────────────────────────────────────────────────────────────
_KINDS = {
    ChartType.BAR: _vertical_bars,
    ChartType.HBAR: _horizontal_bars,
    ChartType.LINE: _lines,
    ChartType.AREA: _lines,
    ChartType.SHARE: _share,
    ChartType.HEATMAP: _heatmap,
    ChartType.SCATTER: _scatter,
}


def is_drawable(data: ChartData) -> bool:
    """Las tablas y las cifras sueltas no se dibujan: cada formato tiene las suyas."""
    return data.type in _KINDS and not data.is_empty


def plot(data: ChartData, width: float = FULL) -> Scene:
    return _KINDS[data.type](data, width)


def sparkline(values: Sequence[float | None], width: float, height: float, color: str) -> Scene:
    """Evolución en miniatura: la forma, sin ejes ni cifras."""
    scene = Scene(width, height)
    known = [v for v in values if v is not None]
    if len(known) < 2:
        return scene
    low, high = min(known), max(known)
    pad = 3.0
    if low == high:
        low, high = low - 1, high + 1
    scale = Scale(low, high, height - pad, pad, ())
    step = (width - 2 * pad) / (len(values) - 1)
    points = [(pad + step * i, scale(v) if v is not None else None) for i, v in enumerate(values)]
    for run in _runs(points):
        if len(run) > 1:
            scene.add(Line(tuple(run), color, 1.75))
    last = [(x, y) for x, y in points if y is not None][-1]
    scene.add(Dot(*last, 2.75, color))
    return scene
