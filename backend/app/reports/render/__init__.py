"""Exportación de informes. Cada formato se carga cuando se pide."""

from __future__ import annotations

from importlib import import_module
from typing import Literal

from app.reports.document import ReportDocument

ExportFormat = Literal["pdf", "pptx", "docx", "xlsx", "html", "md"]

_OFFICE = "application/vnd.openxmlformats-officedocument"
FORMATS: dict[ExportFormat, str] = {
    "pdf": "application/pdf",
    "pptx": f"{_OFFICE}.presentationml.presentation",
    "docx": f"{_OFFICE}.wordprocessingml.document",
    "xlsx": f"{_OFFICE}.spreadsheetml.sheet",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}


def render_report(document: ReportDocument, kind: ExportFormat) -> bytes:
    module = import_module(f"app.reports.render.{kind}")
    content: bytes = module.render(document)
    return content
