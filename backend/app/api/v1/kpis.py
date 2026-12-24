"""KPIs: catálogo, valores y definiciones propias con fórmula."""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Mapping
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.common import (
    ApiModel,
    Input,
    KpiOut,
    Message,
    kpi_outputs,
    metric_history,
)
from app.api.v1.projects import has_mixed_currency, portfolio_history
from app.auth.deps import CurrentUser, Principal, Writer
from app.authz.projects import list_projects, require_project
from app.context import AppContext, Ctx, Db
from app.errors import ForbiddenError, InvalidError, NotFoundError
from app.intelligence.kpi.catalog import UNITS, builtin_kpis
from app.intelligence.kpi.formula import FUNCTION_NAMES, FormulaError, parse_formula
from app.intelligence.kpi.metrics import aggregate_metrics, metric_catalog
from app.models import KpiDefinition
from app.schemas.domain import ClaimType
from app.services import audit
from app.services.kpis import to_kpi, workspace_kpis
from app.services.projects import analyze_project, analyze_projects
from app.services.snapshots import load_history

router = APIRouter(prefix="/kpis", tags=["kpis"])

Unit = Literal["pct", "points", "ratio", "currency", "hours", "days", "count", "number"]
History = list[tuple[str, Mapping[str, float | None]]]


class MetricOut(ApiModel):
    key: str
    label: str
    unit: str
    group: str
    agg: str


class FormulaHelpOut(ApiModel):
    metrics: list[MetricOut]
    functions: list[str]
    units: list[str]


class KpiThresholds(Input):
    yellow: float
    orange: float
    red: float


class KpiIn(Input):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=600)] | None = None
    formula: Annotated[str, StringConstraints(min_length=1, max_length=400)]
    unit: Unit = "number"
    direction: Literal["up", "down"] = "up"
    target: float | None = None
    thresholds: KpiThresholds | None = None

    @model_validator(mode="after")
    def _ordered(self) -> KpiIn:
        if self.thresholds is None:
            return self
        steps = [self.thresholds.yellow, self.thresholds.orange, self.thresholds.red]
        if steps != sorted(steps, reverse=self.direction == "up"):
            order = "de mayor a menor" if self.direction == "up" else "de menor a mayor"
            raise ValueError(
                f"Los umbrales deben ir {order}: amarillo, naranja y rojo empeoran en ese orden."
            )
        return self


class KpiDefinitionOut(ApiModel):
    id: uuid.UUID
    key: str
    name: str
    description: str | None
    formula: str
    unit: str
    direction: str
    target: float | None
    thresholds: dict[str, float]
    can_edit: bool


class KpiPreviewIn(Input):
    kpi: KpiIn
    project_id: uuid.UUID | None = None


class CatalogKpiOut(ApiModel):
    key: str
    name: str
    category: str
    description: str
    formula: str
    unit: str
    direction: str
    target: float | None
    thresholds: dict[str, float]
    claim: ClaimType
    is_custom: bool


async def kpi_scope(
    context: AppContext, db: AsyncSession, principal: Principal, project_id: uuid.UUID | None
) -> tuple[dict[str, float | None], History]:
    """Métricas de hoy y su histórico, de un proyecto o de toda la cartera."""
    if project_id is not None:
        project = await require_project(db, principal, project_id)
        analysis = await analyze_project(context, db, principal.tenant, project)
        history = await load_history(db, [project.id], before=context.today())
        return analysis.metrics, metric_history(history[project.id])
    projects = await list_projects(db, principal)
    analyses = await analyze_projects(context, db, principal.tenant, projects)
    past = await portfolio_history(context, db, projects)
    metrics = aggregate_metrics(
        [a.metrics for a in analyses.values()], mixed_currency=has_mixed_currency(projects)
    )
    return metrics, list(past)


@router.get("/metrics")
async def read_metrics(_: CurrentUser) -> FormulaHelpOut:
    return FormulaHelpOut(
        metrics=[MetricOut.model_validate(m) for m in metric_catalog().values()],
        functions=list(FUNCTION_NAMES),
        units=list(UNITS),
    )


@router.get("/catalog")
async def read_catalog(principal: CurrentUser, db: Db) -> list[CatalogKpiOut]:
    kpis = await workspace_kpis(db, principal.tenant.id)
    return [
        CatalogKpiOut(
            key=k.key,
            name=k.name,
            category=k.category,
            description=k.description,
            formula=k.formula.source,
            unit=k.unit,
            direction=k.direction,
            target=k.target,
            thresholds=dict(k.thresholds),
            claim=k.claim,
            is_custom=k.is_custom,
        )
        for k in kpis.values()
    ]


@router.get("/values")
async def read_values(
    principal: CurrentUser, context: Ctx, db: Db, project_id: uuid.UUID | None = None
) -> list[KpiOut]:
    metrics, history = await kpi_scope(context, db, principal, project_id)
    kpis = await workspace_kpis(db, principal.tenant.id)
    return kpi_outputs(list(kpis.values()), metrics, history)


def _check(formula: str) -> None:
    try:
        parse_formula(formula, metric_catalog().keys())
    except FormulaError as exc:
        raise InvalidError(str(exc), code="formula") from exc


def _definition(body: KpiIn) -> KpiDefinition:
    _check(body.formula)
    return KpiDefinition(
        key="vista-previa",
        name=body.name,
        description=body.description,
        formula=body.formula,
        unit=body.unit,
        direction=body.direction,
        target=body.target,
        thresholds=body.thresholds.model_dump() if body.thresholds else {},
    )


@router.post("/preview")
async def preview_kpi(body: KpiPreviewIn, principal: CurrentUser, context: Ctx, db: Db) -> KpiOut:
    """Valor e histórico de una fórmula antes de guardarla."""
    kpi = to_kpi(_definition(body.kpi))
    metrics, history = await kpi_scope(context, db, principal, body.project_id)
    return kpi_outputs([kpi], metrics, history)[0]


def _slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:48] or "kpi"


def _out(item: KpiDefinition, principal: Principal) -> KpiDefinitionOut:
    return KpiDefinitionOut(
        id=item.id,
        key=item.key,
        name=item.name,
        description=item.description,
        formula=item.formula,
        unit=item.unit,
        direction=item.direction,
        target=item.target,
        thresholds=item.thresholds or {},
        can_edit=principal.is_admin
        or (principal.can_write and item.created_by == principal.user.id),
    )


@router.get("/custom")
async def list_custom(principal: CurrentUser, db: Db) -> list[KpiDefinitionOut]:
    rows = await db.scalars(
        select(KpiDefinition)
        .where(KpiDefinition.tenant_id == principal.tenant.id)
        .order_by(KpiDefinition.name)
    )
    return [_out(r, principal) for r in rows]


@router.post("/custom", status_code=201)
async def add_custom(body: KpiIn, principal: Writer, db: Db) -> KpiDefinitionOut:
    item = _definition(body)
    base = _slug(body.name)
    used = set(builtin_kpis()) | set(
        await db.scalars(
            select(KpiDefinition.key).where(KpiDefinition.tenant_id == principal.tenant.id)
        )
    )
    key, number = f"mi_{base}", 2
    while key in used:
        key, number = f"mi_{base}_{number}", number + 1
    item.key = key
    item.tenant_id = principal.tenant.id
    item.created_by = principal.user.id
    db.add(item)
    audit.record(
        db, tenant_id=principal.tenant.id, user_id=principal.user.id, action="kpi.created", key=key
    )
    await db.commit()
    return _out(item, principal)


async def _editable(db: AsyncSession, principal: Principal, kpi_id: uuid.UUID) -> KpiDefinition:
    item = await db.scalar(
        select(KpiDefinition).where(
            KpiDefinition.id == kpi_id, KpiDefinition.tenant_id == principal.tenant.id
        )
    )
    if item is None:
        raise NotFoundError("Este KPI ya no existe.")
    if not principal.is_admin and item.created_by != principal.user.id:
        raise ForbiddenError("Solo quien creó el KPI o un administrador puede cambiarlo.")
    return item


@router.put("/custom/{kpi_id}")
async def update_custom(
    kpi_id: uuid.UUID, body: KpiIn, principal: Writer, db: Db
) -> KpiDefinitionOut:
    """La clave no cambia: los paneles e informes que lo usan siguen funcionando."""
    item = await _editable(db, principal, kpi_id)
    _check(body.formula)
    for name, value in body.model_dump(exclude={"thresholds"}).items():
        setattr(item, name, value)
    item.thresholds = body.thresholds.model_dump() if body.thresholds else {}
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="kpi.updated",
        key=item.key,
    )
    await db.commit()
    return _out(item, principal)


@router.delete("/custom/{kpi_id}")
async def delete_custom(kpi_id: uuid.UUID, principal: Writer, db: Db) -> Message:
    item = await _editable(db, principal, kpi_id)
    await db.delete(item)
    audit.record(
        db,
        tenant_id=principal.tenant.id,
        user_id=principal.user.id,
        action="kpi.deleted",
        key=item.key,
    )
    await db.commit()
    return Message(detail="KPI borrado.")
