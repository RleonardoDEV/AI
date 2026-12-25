"""Dibujos como imagen PNG, para los formatos que no admiten vectores."""

from __future__ import annotations

from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from app.reports.scene import Area, Box, Dot, Label, Line, Scene
from app.reports.theme import FONTS, LIGHT, rgb

# Se dibuja al doble y se reduce: Pillow no suaviza los bordes por sí solo.
_OVERSAMPLING = 2


@lru_cache(maxsize=64)
def _font(face: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"{face}.ttf"), size)


def _fill(name: str, opacity: float = 1) -> tuple[int, int, int, int]:
    return (*rgb(LIGHT.get(name, name)), round(255 * opacity))


def _dashes(line: Line) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Trazo discontinuo: Pillow solo sabe dibujar líneas seguidas."""
    assert line.dash is not None
    on, off = line.dash
    (x1, y1), (x2, y2) = line.points[0], line.points[-1]
    length = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 or 1
    dx, dy = (x2 - x1) / length, (y2 - y1) / length
    pieces, at = [], 0.0
    while at < length:
        end = min(at + on, length)
        pieces.append(((x1 + dx * at, y1 + dy * at), (x1 + dx * end, y1 + dy * end)))
        at += on + off
    return pieces


def to_png(scene: Scene, scale: float = 2) -> bytes:
    """`scale` son los píxeles por unidad de dibujo."""
    k = scale * _OVERSAMPLING
    size = (round(scene.width * k), round(scene.height * k))
    image = Image.new("RGBA", size, (*rgb(LIGHT["surface"]), 255))
    draw = ImageDraw.Draw(image)

    def at(point: tuple[float, float]) -> tuple[float, float]:
        return point[0] * k, point[1] * k

    for item in scene.items:
        match item:
            case Box():
                box = (item.x * k, item.y * k, (item.x + item.w) * k, (item.y + item.h) * k)
                radius = min(item.radius, item.w, item.h) * k
                # Pillow ordena las esquinas igual que `Box`.
                draw.rounded_rectangle(box, radius, _fill(item.fill), corners=item.corners)
            case Line():
                width = max(round(item.width * k), 1)
                pieces = _dashes(item) if item.dash else [item.points]
                for piece in pieces:
                    draw.line([at(p) for p in piece], _fill(item.stroke), width, joint="curve")
                if item.width > 1 and not item.dash:
                    # Extremos redondeados, como en el PDF.
                    for x, y in (at(item.points[0]), at(item.points[-1])):
                        r = width / 2
                        draw.ellipse((x - r, y - r, x + r, y + r), _fill(item.stroke))
            case Area():
                points = [at(p) for p in item.points]
                if item.opacity < 1:
                    layer = Image.new("RGBA", size, (0, 0, 0, 0))
                    ImageDraw.Draw(layer).polygon(points, _fill(item.fill, item.opacity))
                    image.alpha_composite(layer)
                    draw = ImageDraw.Draw(image)
                else:
                    draw.polygon(points, _fill(item.fill))
            case Dot():
                x, y = at((item.x, item.y))
                for r, color in ((item.r + item.ring, "surface"), (item.r, item.fill)):
                    if r > item.r or color == item.fill:
                        draw.ellipse((x - r * k, y - r * k, x + r * k, y + r * k), _fill(color))
            case Label():
                anchor = {"start": "ls", "middle": "ms", "end": "rs"}[item.anchor]
                font = _font(item.face, round(item.size * k))
                draw.text(at((item.x, item.y)), item.text, _fill(item.fill), font, anchor)
    final = image.convert("RGB").resize(
        (round(scene.width * scale), round(scene.height * scale)), Image.Resampling.LANCZOS
    )
    target = BytesIO()
    final.save(target, "PNG", optimize=True, dpi=(192, 192))
    return target.getvalue()
