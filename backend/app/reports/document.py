"""Un informe listo para escribirse en cualquier formato.

Aquí se decide lo que es igual en todos: cómo se numeran las fuentes, qué marca lleva
cada afirmación y cómo se escribe un indicador. Los exportadores solo maquetan.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

from app import formatting as fmt
from app.brand import APP_NAME
from app.charts.spec import ChartType
from app.intelligence.grading import plural
from app.labels import DIMENSION
from app.models import Report, ReportStatus
from app.reports.blocks import (
    Block,
    ChartBlock,
    HeadingBlock,
    HealthBlock,
    HealthRow,
    KpiTile,
    ReportStatement,
    StatementsBlock,
)
from app.schemas.domain import ClaimType, HealthStatus

# Las mismas palabras que en pantalla.
_TAGS = {
    ClaimType.PREDICTION: "Previsión",
    ClaimType.INFERENCE: "Deducción",
    ClaimType.RECOMMENDATION: "Recomendación",
}


# ── Textos comunes ──────────────────────────────────────────────────────────
def tag(item: ReportStatement) -> str | None:
    """Lo que no es un hecho lo dice. Una cifra que no consta en su fuente, también."""
    marks = [_TAGS[item.claim_type]] if item.claim_type in _TAGS else []
    if item.unverified:
        marks.append(f"Sin contrastar: {', '.join(item.unverified)}")
    return " · ".join(marks) or None


def tile_change(tile: KpiTile, currency: str) -> str | None:
    """Variación semanal, o None si al redondear no ha cambiado."""
    if tile.delta is None:
        return None
    text = fmt.change(tile.delta, tile.unit, currency)
    return text if any(c in "123456789" for c in text) else None


def chart_caption(block: ChartBlock) -> str:
    """Lo que se ve en el gráfico, cuando el título ya está escrito encima."""
    text = block.caption.removeprefix(f"{block.data.title}: ")
    return text[:1].upper() + text[1:]


def chart_subtitle(block: ChartBlock) -> str | None:
    """Lo que se ve en el gráfico, sin repetir su título."""
    data = block.data
    if data.type in (ChartType.LINE, ChartType.AREA) and len(data.series) == 1:
        text = block.caption.removeprefix(f"{data.title}: ").removeprefix(
            f"{data.series[0].label} "
        )
        return text[:1].upper() + text[1:].rstrip(".")
    if data.subtitle and data.subtitle.casefold() in data.title.casefold():
        return None
    return data.subtitle


@dataclass(frozen=True, slots=True)
class Source:
    """Fuente citada, con el número que lleva en el texto."""

    number: int
    citation: str
    modified_at: dt.datetime | None

    @property
    def text(self) -> str:
        if self.modified_at is None:
            return self.citation
        return f"{self.citation} · {fmt.short_date(self.modified_at.date())}"


@dataclass(frozen=True, slots=True)
class Section:
    """Un apartado: su título y lo que contiene."""

    heading: str | None
    blocks: tuple[Block, ...]

    def names(self, block: Block) -> bool:
        """¿El título del apartado ya es el de este bloque? Entonces no se repite."""
        return (
            isinstance(block, ChartBlock)
            and block is self.blocks[0]
            and self.heading is not None
            and self.heading.casefold() == block.data.title.casefold()
        )


@dataclass(frozen=True, slots=True)
class HealthDigest:
    """Salud de un proyecto: lo que tiene problemas se explica; lo demás se agrupa."""

    problems: tuple[tuple[str, HealthStatus, str], ...]
    good: tuple[str, ...]
    unknown: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReportDocument:
    title: str
    workspace: str
    projects: tuple[str, ...]
    is_portfolio: bool
    as_of: dt.date
    audience: str
    is_draft: bool
    is_demo: bool
    author: str | None
    blocks: tuple[Block, ...]
    sources: tuple[Source, ...]
    # (bloque, evidencia) → número de fuente.
    numbers: dict[tuple[str, str], int]

    @classmethod
    def of(
        cls,
        report: Report,
        blocks: Sequence[Block],
        *,
        workspace: str,
        projects: Sequence[str],
        author: str | None,
        is_demo: bool,
    ) -> ReportDocument:
        sources, numbers = _number(blocks)
        return cls(
            title=report.title,
            workspace=workspace,
            projects=tuple(projects),
            is_portfolio=report.project_id is None,
            as_of=report.as_of,
            audience=report.audience,
            is_draft=report.status == ReportStatus.DRAFT,
            is_demo=is_demo,
            author=author,
            blocks=tuple(blocks),
            sources=sources,
            numbers=numbers,
        )

    # ── Portada ─────────────────────────────────────────────────────────
    @property
    def dated(self) -> str:
        return f"Datos a {fmt.long_date(self.as_of)}"

    @property
    def subject(self) -> str | None:
        """De qué trata, si el título no lo dice ya."""
        if self.is_portfolio:
            return plural(len(self.projects), "proyecto", "proyectos")
        name = self.projects[0] if self.projects else ""
        return None if name in self.title else name or None

    @property
    def facts(self) -> list[str]:
        """Línea bajo el título."""
        audience = f"Para {self.audience[:1].lower()}{self.audience[1:]}" if self.audience else None
        return [f for f in (self.subject, self.dated, audience) if f]

    @property
    def marks(self) -> list[str]:
        """Avisos que tienen que verse antes que el contenido."""
        return [
            *(["Borrador"] if self.is_draft else []),
            *(["Datos de demostración"] if self.is_demo else []),
        ]

    # ── Contenido ───────────────────────────────────────────────────────
    def sections(self) -> list[Section]:
        found: list[tuple[str | None, list[Block]]] = [(None, [])]
        for block in self.blocks:
            if isinstance(block, HeadingBlock):
                found.append((block.text, []))
            else:
                found[-1][1].append(block)
        return [Section(h, tuple(b)) for h, b in found if h is not None or b]

    def cited(self, block: StatementsBlock, item: ReportStatement) -> list[int]:
        ids = ((block.id, i) for i in item.evidence_ids)
        return sorted({self.numbers[key] for key in ids if key in self.numbers})

    def is_next_step(self, block: StatementsBlock, index: int) -> bool:
        """¿Es la sugerencia que responde a la afirmación de encima?"""
        item = block.items[index]
        if index == 0 or item.claim_type is not ClaimType.RECOMMENDATION:
            return False
        cited = self.cited(block, item)
        return bool(cited) and cited == self.cited(block, block.items[index - 1])

    def later(self, block: Block) -> str | None:
        """Aviso de un bloque con datos de otra fecha que el resto."""
        when = getattr(block, "as_of", self.as_of)
        return None if when == self.as_of else f"Datos a {fmt.short_date(when)}"

    @property
    def notes(self) -> list[str]:
        """Cómo leer el informe. Va al final, junto a las fuentes."""
        engines = sorted(
            {b.engine for b in self.blocks if isinstance(b, StatementsBlock)} - {"local"}
        )
        notes = [
            f"Las cifras las calcula {APP_NAME} a partir de los datos de cada proyecto, y cada "
            "número remite a su fuente. «Previsión» señala lo que sale de un pronóstico; "
            "«Recomendación», una propuesta; «Deducción», una conclusión que no consta como tal."
        ]
        if engines:
            notes.append(
                f"Hay textos redactados con IA ({', '.join(engines)}) a partir de estas mismas "
                "fuentes. Las cifras que no aparecen en ellas van señaladas."
            )
        versions = {b.rules_version for b in self.blocks if isinstance(b, HealthBlock)}
        if versions:
            notes.append(f"Salud calculada con las reglas v{', '.join(sorted(versions))}.")
        if self.is_demo:
            notes.append("Los proyectos, las personas y las cifras de este informe son inventados.")
        return notes


def _number(blocks: Sequence[Block]) -> tuple[tuple[Source, ...], dict[tuple[str, str], int]]:
    """Numera las fuentes por orden de aparición. La misma fuente, el mismo número."""
    sources: list[Source] = []
    known: dict[tuple[str, dt.datetime | None], int] = {}
    numbers: dict[tuple[str, str], int] = {}
    for block in blocks:
        if not isinstance(block, StatementsBlock):
            continue
        evidence = {c.evidence_id: c for c in block.evidence}
        for item in block.items:
            for evidence_id in item.evidence_ids:
                citation = evidence.get(evidence_id)
                if citation is None:
                    continue
                key = (citation.citation, citation.modified_at)
                if key not in known:
                    known[key] = len(sources) + 1
                    sources.append(Source(known[key], *key))
                numbers[(block.id, evidence_id)] = known[key]
    return tuple(sources), numbers


def digest(row: HealthRow) -> HealthDigest:
    problems, good, unknown = [], [], []
    for cell in row.dimensions:
        name = DIMENSION[cell.dimension]
        if cell.status is HealthStatus.UNKNOWN:
            unknown.append(name)
        elif cell.status is HealthStatus.GREEN:
            good.append(name)
        else:
            problems.append((name, cell.status, cell.reason or ""))
    problems.sort(key=lambda p: -p[1].rank)
    return HealthDigest(tuple(problems), tuple(good), tuple(unknown))
