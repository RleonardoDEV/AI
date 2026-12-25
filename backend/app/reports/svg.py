"""Dibujos en SVG. Los colores son variables CSS, para que sigan el tema claro u oscuro."""

from __future__ import annotations

from html import escape

from app.reports.scene import Area, Box, Dot, Item, Label, Line, Scene
from app.reports.theme import DISPLAY, STRONG


def _n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"


def _paint(color: str) -> str:
    return color if color.startswith("#") else f"var(--{color})"


def _box_path(box: Box) -> str:
    r = min(box.radius, box.w / 2, box.h / 2) if all(box.corners) else box.radius
    tl, tr, br, bl = (r if on else 0 for on in box.corners)
    x, y, right, bottom = box.x, box.y, box.x + box.w, box.y + box.h
    return (
        f"M{_n(x + tl)} {_n(y)}H{_n(right - tr)}"
        + (f"A{_n(tr)} {_n(tr)} 0 0 1 {_n(right)} {_n(y + tr)}" if tr else "")
        + f"V{_n(bottom - br)}"
        + (f"A{_n(br)} {_n(br)} 0 0 1 {_n(right - br)} {_n(bottom)}" if br else "")
        + f"H{_n(x + bl)}"
        + (f"A{_n(bl)} {_n(bl)} 0 0 1 {_n(x)} {_n(bottom - bl)}" if bl else "")
        + f"V{_n(y + tl)}"
        + (f"A{_n(tl)} {_n(tl)} 0 0 1 {_n(x + tl)} {_n(y)}" if tl else "")
        + "Z"
    )


def _element(item: Item) -> str:
    match item:
        case Box():
            return f'<path d="{_box_path(item)}" fill="{_paint(item.fill)}"/>'
        case Line():
            points = " ".join(f"{_n(x)},{_n(y)}" for x, y in item.points)
            dash = f' stroke-dasharray="{_n(item.dash[0])} {_n(item.dash[1])}"' if item.dash else ""
            return (
                f'<polyline points="{points}" fill="none" stroke="{_paint(item.stroke)}" '
                f'stroke-width="{_n(item.width)}" stroke-linejoin="round" '
                f'stroke-linecap="{"butt" if item.dash or item.width <= 1 else "round"}"{dash}/>'
            )
        case Area():
            points = " ".join(f"{_n(x)},{_n(y)}" for x, y in item.points)
            opacity = f' fill-opacity="{_n(item.opacity)}"' if item.opacity < 1 else ""
            return f'<polygon points="{points}" fill="{_paint(item.fill)}"{opacity}/>'
        case Dot():
            ring = f' stroke="var(--surface)" stroke-width="{_n(item.ring)}"' if item.ring else ""
            r = item.r + item.ring / 2
            return (
                f'<circle cx="{_n(item.x)}" cy="{_n(item.y)}" r="{_n(r)}" '
                f'fill="{_paint(item.fill)}"{ring}/>'
            )
        case Label():
            weight = ' font-weight="600"' if item.face in (STRONG, DISPLAY) else ""
            anchor = f' text-anchor="{item.anchor}"' if item.anchor != "start" else ""
            return (
                f'<text x="{_n(item.x)}" y="{_n(item.y)}" font-size="{_n(item.size)}" '
                f'fill="{_paint(item.fill)}"{anchor}{weight}>{escape(item.text)}</text>'
            )


def to_svg(scene: Scene, *, label: str = "", decorative: bool = False) -> str:
    about = 'aria-hidden="true"' if decorative else f'role="img" aria-label="{escape(label)}"'
    body = "".join(_element(i) for i in scene.items)
    return (
        f'<svg viewBox="0 0 {_n(scene.width)} {_n(scene.height)}" width="{_n(scene.width)}" '
        f'height="{_n(scene.height)}" {about}>{body}</svg>'
    )
