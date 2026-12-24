"""Paneles: widgets, plantillas y paneles iniciales de un espacio."""

from __future__ import annotations

import uuid
from typing import Any

from app.charts.library import DashboardTemplate, dashboard_templates
from app.models import Dashboard, Tenant


def template_widgets(template: DashboardTemplate) -> list[dict[str, Any]]:
    """Widgets de una plantilla, como los guardaría una persona."""
    return [
        {
            "id": uuid.uuid4().hex[:8],
            "kind": "chart",
            "width": w.width,
            "title": w.title,
            "text": None,
            "spec": w.spec.model_dump(mode="json", exclude_defaults=True),
        }
        for w in template.widgets
    ]


def starter_dashboards(tenant: Tenant, owner_id: uuid.UUID) -> list[Dashboard]:
    """Paneles compartidos con los que empieza un espacio nuevo."""
    return [
        Dashboard(
            tenant_id=tenant.id,
            name=t.name,
            description=t.description,
            owner_id=owner_id,
            is_shared=True,
            widgets=template_widgets(t),
        )
        for t in dashboard_templates().values()
    ]
