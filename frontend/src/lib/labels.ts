// Nombres en español de los valores del dominio (los mismos que `backend/app/labels.py`).
import type {
  ClaimType,
  HealthDimension,
  HealthStatus,
  Level,
  ProjectRole,
  ProjectStatus,
  RegisterKind,
  RegisterStatus,
  RiskStatus,
  TaskStatus,
  UserRole,
} from "@/api/schema";

export const TASK_STATUS: Record<TaskStatus, string> = {
  NOT_STARTED: "Pendiente",
  IN_PROGRESS: "En curso",
  BLOCKED: "Bloqueada",
  DONE: "Terminada",
  CANCELLED: "Cancelada",
};
export const RISK_STATUS: Record<RiskStatus, string> = {
  OPEN: "Abierto",
  MITIGATING: "Mitigando",
  CLOSED: "Cerrado",
  ACCEPTED: "Aceptado",
};
export const LEVEL: Record<Level, string> = { LOW: "Baja", MEDIUM: "Media", HIGH: "Alta" };
export const IMPACT: Record<Level, string> = { LOW: "Bajo", MEDIUM: "Medio", HIGH: "Alto" };
export const REGISTER_KIND: Record<RegisterKind, string> = {
  ISSUE: "Incidencia",
  CHANGE: "Cambio",
  DECISION: "Decisión",
};
export const REGISTER_STATUS: Record<RegisterStatus, string> = {
  OPEN: "Abierta",
  IN_PROGRESS: "En curso",
  RESOLVED: "Resuelta",
  REJECTED: "Rechazada",
};
export const HEALTH: Record<HealthStatus, string> = {
  GREEN: "En buen estado",
  YELLOW: "A vigilar",
  ORANGE: "En riesgo",
  RED: "Crítico",
  UNKNOWN: "Sin datos",
};
export const HEALTH_ORDER: readonly HealthStatus[] = ["RED", "ORANGE", "YELLOW", "GREEN", "UNKNOWN"];
export const DIMENSION: Record<HealthDimension, string> = {
  SCHEDULE: "Plazo",
  BUDGET: "Presupuesto",
  RESOURCES: "Equipo",
  SCOPE: "Alcance",
  QUALITY: "Calidad",
  DEPENDENCIES: "Dependencias",
  CUSTOMER: "Cliente",
};
export const DIMENSIONS = Object.keys(DIMENSION) as HealthDimension[];
export const PROJECT_STATUS: Record<ProjectStatus, string> = {
  PLANNING: "En preparación",
  ACTIVE: "En marcha",
  ON_HOLD: "En pausa",
  CLOSED: "Cerrado",
};
export const PROJECT_ROLE: Record<ProjectRole, string> = {
  OWNER: "Responsable",
  EDITOR: "Puede editar",
  VIEWER: "Solo lectura",
};
export const USER_ROLE: Record<UserRole, string> = {
  ADMIN: "Administración",
  MEMBER: "Miembro",
  VIEWER: "Solo lectura",
};
export const CLAIM: Record<ClaimType, string> = {
  FACT: "Dato",
  PREDICTION: "Previsión",
  INFERENCE: "Deducción",
  RECOMMENDATION: "Recomendación",
};
