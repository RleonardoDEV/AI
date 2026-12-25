"""Nombres en español de los valores del dominio, para informes y exportaciones."""

from __future__ import annotations

from app.schemas.domain import (
    HealthDimension,
    HealthStatus,
    Level,
    RegisterKind,
    RegisterStatus,
    RiskStatus,
    TaskStatus,
)

TASK_STATUS = {
    TaskStatus.NOT_STARTED: "Pendiente",
    TaskStatus.IN_PROGRESS: "En curso",
    TaskStatus.BLOCKED: "Bloqueada",
    TaskStatus.DONE: "Terminada",
    TaskStatus.CANCELLED: "Cancelada",
}
RISK_STATUS = {
    RiskStatus.OPEN: "Abierto",
    RiskStatus.MITIGATING: "Mitigando",
    RiskStatus.CLOSED: "Cerrado",
    RiskStatus.ACCEPTED: "Aceptado",
}
LEVEL = {Level.LOW: "Baja", Level.MEDIUM: "Media", Level.HIGH: "Alta"}
# El impacto es masculino.
IMPACT = {Level.LOW: "Bajo", Level.MEDIUM: "Medio", Level.HIGH: "Alto"}
REGISTER_KIND = {
    RegisterKind.ISSUE: "Incidencia",
    RegisterKind.CHANGE: "Cambio",
    RegisterKind.DECISION: "Decisión",
}
REGISTER_STATUS = {
    RegisterStatus.OPEN: "Abierta",
    RegisterStatus.IN_PROGRESS: "En curso",
    RegisterStatus.RESOLVED: "Resuelta",
    RegisterStatus.REJECTED: "Rechazada",
}
HEALTH = {
    HealthStatus.GREEN: "En buen estado",
    HealthStatus.YELLOW: "A vigilar",
    HealthStatus.ORANGE: "En riesgo",
    HealthStatus.RED: "Crítico",
    HealthStatus.UNKNOWN: "Sin datos",
}
DIMENSION = {
    HealthDimension.SCHEDULE: "Plazo",
    HealthDimension.BUDGET: "Presupuesto",
    HealthDimension.RESOURCES: "Equipo",
    HealthDimension.SCOPE: "Alcance",
    HealthDimension.QUALITY: "Calidad",
    HealthDimension.DEPENDENCIES: "Dependencias",
    HealthDimension.CUSTOMER: "Cliente",
}
