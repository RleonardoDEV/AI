"""De las recetas a los bloques: aquí se calculan y se congelan los datos."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.assistant.answer import Draft, verify
from app.assistant.toolbox import Toolbox, ToolInputError
from app.auth.deps import Principal
from app.charts.describe import describe_chart
from app.charts.engine import run_chart
from app.charts.library import chart_library
from app.charts.rows import ChartSource
from app.charts.spec import ChartError
from app.context import AppContext
from app.errors import InvalidError
from app.intelligence.kpi.catalog import kpi_value
from app.models import Project
from app.reports.blocks import (
    Block,
    ChartBlock,
    ChartRecipe,
    DataBlock,
    HeadingBlock,
    HealthBlock,
    HealthCell,
    HealthRecipe,
    HealthRow,
    KpisBlock,
    KpisRecipe,
    KpiTile,
    Recipe,
    ReportStatement,
    Scope,
    StatementsBlock,
    TextBlock,
    TopicRecipe,
)
from app.reports.templates import ReportTemplate
from app.reports.topics import TOPICS, has_goals, scope_of
from app.schemas.citations import CitationOut
from app.services.charts import chart_source
from app.services.kpis import MetricHistory, current_metrics


class ReportError(InvalidError):
    """No se puede montar el bloque. El mensaje se muestra tal cual."""


@dataclass(slots=True)
class Builder:
    """Calcula bloques sobre unos proyectos ya autorizados."""

    box: Toolbox
    source: ChartSource
    metrics: dict[str, float | None]
    history: MetricHistory
    days: int

    @classmethod
    async def open(
        cls,
        context: AppContext,
        principal: Principal,
        projects: Sequence[Project],
        *,
        scope: Scope,
        days: int,
    ) -> Builder:
        focus = projects[0] if scope == "project" else None
        box = Toolbox(context, principal, projects, focus=focus)
        async with context.db.sessions() as db:
            source = await chart_source(context, db, principal, [p.id for p in projects])
            metrics, history = await current_metrics(context, db, principal.tenant, projects)
        return cls(box, source, dict(metrics), history, days)

    async def template(self, template: ReportTemplate) -> list[Block]:
        blocks: list[Block] = []
        with_goals = template.uses_goals and await has_goals(self.box)
        for content in template.for_scope(scope_of(self.box), has_goals=with_goals):
            if isinstance(content, str):
                blocks.append(HeadingBlock(text=content))
            else:
                blocks.append(await self.block(content))
        return blocks

    async def refresh(self, blocks: Sequence[Block]) -> list[Block]:
        """Los mismos bloques con los datos de hoy. Lo escrito a mano no se toca."""
        fresh: list[Block] = []
        for block in blocks:
            if isinstance(block, HeadingBlock | TextBlock):
                fresh.append(block)
                continue
            new = await self.block(block.recipe)
            new.id = block.id
            if isinstance(new, ChartBlock) and isinstance(block, ChartBlock):
                new.width = block.width
                if block.title:
                    rename(new, block.title)
            fresh.append(new)
        return fresh

    async def block(self, recipe: Recipe) -> DataBlock:
        match recipe:
            case TopicRecipe():
                return await self._topic(recipe)
            case KpisRecipe():
                return self._kpis(recipe)
            case ChartRecipe():
                return self._chart(recipe)
            case HealthRecipe():
                return self._health(recipe)

    async def _topic(self, recipe: TopicRecipe) -> StatementsBlock:
        topic = TOPICS.get(recipe.topic)
        if topic is None or scope_of(self.box) not in topic.scopes:
            raise ReportError(f"El tema «{recipe.topic}» no está disponible para este informe.")
        try:
            found = await topic.compose(self.box, self.days)
        except ToolInputError as exc:
            raise ReportError(str(exc)) from exc
        items = []
        for finding in found:
            draft = Draft(
                text=finding.text,
                claim_type=finding.claim_type,
                evidence_ids=list(finding.evidence_ids),
            )
            if (checked := verify(draft, self.box.ledger)) is not None:
                items.append(ReportStatement(**checked.model_dump()))
        ids = dict.fromkeys(i for item in items for i in item.evidence_ids)
        return StatementsBlock(
            as_of=self.box.today,
            recipe=recipe,
            items=items,
            evidence=[CitationOut.of(e) for e in self.box.ledger.subset(ids)],
        )

    def _kpis(self, recipe: KpisRecipe) -> KpisBlock:
        catalog = self.source.kpis
        unknown = [key for key in recipe.keys if key not in catalog]
        if unknown:
            raise ReportError(f"El KPI «{unknown[0]}» no existe.")
        currencies = {p.currency for p in self.box.projects}
        return KpisBlock(
            as_of=self.box.today,
            recipe=recipe,
            items=[
                KpiTile.of(kpi_value(catalog[key], self.metrics, self.history))
                for key in recipe.keys
            ],
            currency=next(iter(currencies)) if len(currencies) == 1 else "EUR",
        )

    def _chart(self, recipe: ChartRecipe) -> ChartBlock:
        spec = recipe.spec
        if recipe.chart is not None:
            found = chart_library().get(recipe.chart)
            if found is None:
                raise ReportError(f"El gráfico «{recipe.chart}» no está en la galería.")
            spec = found.spec
        assert spec is not None
        try:
            data = run_chart(spec, self.source)
        except ChartError as exc:
            raise ReportError(str(exc)) from exc
        if self.box.focus is not None and len(data.series) == 1 and data.series[0].tone is None:
            # El color de cada proyecto sirve para distinguirlo de otros. Aquí no los hay.
            data.series[0].slot = 0
        return ChartBlock(
            as_of=self.box.today,
            recipe=recipe,
            data=data,
            caption=describe_chart(data),
            width=recipe.width,
        )

    def _health(self, recipe: HealthRecipe) -> HealthBlock:
        rows, version = [], ""
        for part in self.source.slices:
            health = part.analysis.health
            version = health.rules_version
            rows.append(
                HealthRow(
                    project_id=part.project.id,
                    code=part.project.code,
                    name=part.project.name,
                    overall=health.overall,
                    dimensions=[
                        HealthCell(
                            dimension=d.dimension,
                            status=d.status,
                            reason=d.reasons[0].text if d.reasons else None,
                        )
                        for d in health.dimensions
                    ],
                )
            )
        rows.sort(key=lambda r: (-r.overall.rank, r.name.casefold()))
        return HealthBlock(as_of=self.box.today, recipe=recipe, rules_version=version, rows=rows)


def rename(block: ChartBlock, title: str | None) -> None:
    """Pone un título propio, o vuelve al del gráfico si se deja vacío."""
    block.title = title
    if title:
        block.data.title = title
        block.caption = describe_chart(block.data)
