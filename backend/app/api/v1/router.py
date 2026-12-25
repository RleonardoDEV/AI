"""Rutas de la versión 1 de la API."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    alerts,
    assistant,
    auth,
    charts,
    comments,
    dashboards,
    documents,
    entra,
    events,
    exchange,
    goals,
    inbox,
    insights,
    items,
    kpis,
    me,
    minutes,
    planning,
    projects,
    reports,
    routines,
    shares,
    workspace,
)

api_router = APIRouter(prefix="/api/v1")
for module in (
    auth,
    entra,
    workspace,
    projects,
    items,
    planning,
    minutes,
    exchange,
    insights,
    kpis,
    goals,
    charts,
    dashboards,
    documents,
    alerts,
    assistant,
    reports,
    shares,
    routines,
    comments,
    inbox,
    me,
    events,
):
    api_router.include_router(module.router)
