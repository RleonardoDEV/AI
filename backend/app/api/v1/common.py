"""Modelos de respuesta compartidos por varios recursos de la API."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.intelligence.evidence import Evidence
from app.intelligence.health.engine import HealthResult
from app.intelligence.kpi.catalog import Kpi, KpiValue, kpi_value
from app.intelligence.kpi.metrics import metric_catalog
from app.models import Alert, ProjectSnapshot
from app.schemas.domain import ClaimType, HealthDimension, HealthStatus


class ApiModel(BaseModel):
    """Respuesta de la API. Se construye desde dataclasses u objetos ORM."""

    model_config = ConfigDict(from_attributes=True)


class Input(BaseModel):
    """Cuerpo de una petición. Un campo desconocido es un error, no se ignora."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Message(ApiModel):
    detail: str


class EvidenceOut(ApiModel):
    evidence_id: str
    claim_type: ClaimType
    summary: str
    citation: str
    source_system: str
    modified_at: dt.datetime | None

    @classmethod
    def of(cls, evidence: Evidence) -> EvidenceOut:
        return cls(
            evidence_id=evidence.evidence_id,
            claim_type=evidence.claim_type,
            summary=evidence.summary,
            citation=evidence.citation(),
            source_system=evidence.source_system,
            modified_at=evidence.modified_at,
        )


class ReasonOut(ApiModel):
    text: str
    evidence: EvidenceOut


class DimensionOut(ApiModel):
    dimension: HealthDimension
    status: HealthStatus
    reasons: list[ReasonOut]


class HealthOut(ApiModel):
    overall: HealthStatus
    rules_version: str
    as_of: dt.date
    dimensions: list[DimensionOut]

    @classmethod
    def of(cls, health: HealthResult) -> HealthOut:
        return cls(
            overall=health.overall,
            rules_version=health.rules_version,
            as_of=health.as_of,
            dimensions=[
                DimensionOut(
                    dimension=d.dimension,
                    status=d.status,
                    reasons=[
                        ReasonOut(text=r.text, evidence=EvidenceOut.of(r.evidence))
                        for r in d.reasons
                    ],
                )
                for d in health.dimensions
            ],
        )


class SeriesPoint(ApiModel):
    label: str
    value: float | None


class KpiInputOut(ApiModel):
    """Métrica base con la que se calculó un KPI: su procedencia inmediata."""

    key: str
    label: str
    unit: str
    value: float | None


class KpiOut(ApiModel):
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
    value: float | None
    status: HealthStatus | None
    previous: float | None
    delta: float | None
    is_improving: bool | None
    series: list[SeriesPoint]
    inputs: list[KpiInputOut]

    @classmethod
    def of(cls, result: KpiValue, metrics: Mapping[str, float | None]) -> KpiOut:
        kpi, catalog = result.kpi, metric_catalog()
        return cls(
            key=kpi.key,
            name=kpi.name,
            category=kpi.category,
            description=kpi.description,
            formula=kpi.formula.source,
            unit=kpi.unit,
            direction=kpi.direction,
            target=kpi.target,
            thresholds=dict(kpi.thresholds),
            claim=kpi.claim,
            is_custom=kpi.is_custom,
            value=result.value,
            status=result.status,
            previous=result.previous,
            delta=result.delta,
            is_improving=result.is_improving,
            series=[SeriesPoint(label=label, value=value) for label, value in result.series],
            inputs=[
                KpiInputOut(
                    key=name,
                    label=catalog[name].label,
                    unit=catalog[name].unit,
                    value=metrics.get(name),
                )
                for name in sorted(kpi.formula.names)
            ],
        )


def kpi_outputs(
    kpis: Sequence[Kpi],
    metrics: Mapping[str, float | None],
    history: Sequence[tuple[str, Mapping[str, float | None]]] = (),
) -> list[KpiOut]:
    return [KpiOut.of(kpi_value(k, metrics, history), metrics) for k in kpis]


def metric_history(
    snapshots: Sequence[ProjectSnapshot],
) -> list[tuple[str, Mapping[str, float | None]]]:
    return [(s.iso_week, s.metrics) for s in snapshots]


class AlertOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_code: str
    project_name: str
    rule_id: str
    severity: str
    title: str
    message: str
    status: str
    iso_week: str
    payload: dict[str, Any]
    history: list[Any]
    created_at: dt.datetime
    updated_at: dt.datetime

    @classmethod
    def of(cls, alert: Alert, *, code: str, name: str) -> AlertOut:
        return cls(
            id=alert.id,
            project_id=alert.project_id,
            project_code=code,
            project_name=name,
            rule_id=alert.rule_id,
            severity=alert.severity,
            title=alert.title,
            message=alert.message,
            status=alert.status,
            iso_week=alert.iso_week,
            payload=alert.payload,
            history=alert.history,
            created_at=alert.created_at,
            updated_at=alert.updated_at,
        )
