"""Rutas de la versión 1 de la API."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    alerts,
    auth,
    events,
    exchange,
    insights,
    items,
    kpis,
    projects,
    workspace,
)

api_router = APIRouter(prefix="/api/v1")
for module in (auth, workspace, projects, items, exchange, insights, kpis, alerts, events):
    api_router.include_router(module.router)
