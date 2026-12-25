"""Genera las fuentes de los informes a partir de Archivo variable (licencia OFL).

Solo hace falta para cambiarlas. Necesita `pip install fonttools brotli` y el
fichero original, de https://github.com/Omnibus-Type/Archivo:

    python scripts/build_fonts.py "Archivo[wdth,wght].ttf"
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

OUT = Path(__file__).parent.parent / "app" / "reports" / "fonts"
# nombre -> (peso, anchura, cifras de ancho fijo)
FACES = {
    "Regular": (400, 100, False),
    "SemiBold": (640, 100, False),
    "Display": (660, 112, False),
    "Tabular": (400, 100, True),
}
# Latín con todos sus acentos, puntuación, monedas y flechas.
RANGES = ((0x20, 0x17F), (0x2010, 0x2027), (0x2030, 0x203A), (0x20A0, 0x20BF), (0x2190, 0x2193))
EXTRA = "\u0218\u0219\u021a\u021b\u02c6\u02da\u02dc\u202f\u2122\u2212\u2248\u2260\u2264\u2265"


def fixed_figures(font: TTFont) -> dict[str, str]:
    """Sustituciones de la función `tnum`: cada cifra ocupa lo mismo."""
    table = font["GSUB"].table
    swaps: dict[str, str] = {}
    for record in table.FeatureList.FeatureRecord:
        if record.FeatureTag == "tnum":
            for index in record.Feature.LookupListIndex:
                for sub in table.LookupList.Lookup[index].SubTable:
                    swaps |= getattr(getattr(sub, "ExtSubTable", sub), "mapping", {})
    return swaps


def build(source: str, name: str, weight: int, width: int, tabular: bool) -> None:
    font = instantiateVariableFont(TTFont(source), {"wght": weight, "wdth": width})
    if tabular:
        swaps = fixed_figures(font)
        for cmap in font["cmap"].tables:
            cmap.cmap = {code: swaps.get(glyph, glyph) for code, glyph in cmap.cmap.items()}
    for record in font["name"].names:
        value = {1: f"Archivo {name}", 2: "Regular", 4: f"Archivo {name}", 6: f"Archivo-{name}"}
        if record.nameID in value:
            record.string = value[record.nameID]
    options = Options()
    options.layout_features = ["kern", "ccmp", "locl", "mark"]
    options.name_IDs = [0, 1, 2, 3, 4, 6, 13, 14]
    options.hinting = False
    subsetter = Subsetter(options)
    codes = {c for low, high in RANGES for c in range(low, high + 1)} | {ord(c) for c in EXTRA}
    subsetter.populate(unicodes=codes)
    subsetter.subset(font)
    font.save(OUT / f"Archivo-{name}.ttf")
    if not tabular:
        font.flavor = "woff2"
        font.save(OUT / f"Archivo-{name}.woff2")


if __name__ == "__main__":
    for face, (weight, width, tabular) in FACES.items():
        build(sys.argv[1], face, weight, width, tabular)
