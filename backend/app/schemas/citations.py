"""Procedencia de un dato, como la ve quien lo lee."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict

from app.intelligence.evidence import Evidence
from app.schemas.domain import ClaimType


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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


class CitationOut(EvidenceOut):
    """Evidencia citada, con la pantalla donde se comprueba."""

    link: str | None

    @classmethod
    def of(cls, evidence: Evidence) -> CitationOut:
        # Solo rutas de la propia aplicación: una dirección ajena no se enlaza.
        path = evidence.document_path
        base = EvidenceOut.of(evidence)
        return cls(**base.model_dump(), link=path if path and path.startswith("/") else None)

    def evidence(self) -> Evidence:
        """La misma evidencia, para contrastar con ella un texto nuevo."""
        return Evidence(
            evidence_id=self.evidence_id,
            claim_type=self.claim_type,
            source_system=self.source_system,
            source_kind="citation",
            summary=self.summary,
            locator=self.citation,
            document_path=self.link,
            modified_at=self.modified_at,
        )
