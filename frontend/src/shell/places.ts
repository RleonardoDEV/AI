import {
  Bell,
  CalendarClock,
  ChartGantt,
  FileText,
  Gauge,
  Inbox,
  LayoutDashboard,
  ListChecks,
  type LucideIcon,
  Settings,
  Target,
} from "lucide-react";

export interface Place {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Otras palabras con las que alguien la buscaría. */
  words?: string;
  end?: boolean;
}

export const HOME: readonly Place[] = [
  { to: "/", label: "Cartera", icon: ChartGantt, words: "inicio portada proyectos horizonte", end: true },
  { to: "/work", label: "Mi trabajo", icon: ListChecks, words: "tareas hoy pendientes parte diario" },
  { to: "/inbox", label: "Bandeja", icon: Inbox, words: "avisos notificaciones menciones" },
];

export const FOLLOW: readonly Place[] = [
  { to: "/goals", label: "Objetivos", icon: Target, words: "okr resultados clave metas" },
  { to: "/reports", label: "Informes", icon: FileText, words: "pdf powerpoint word excel presentación" },
  { to: "/dashboards", label: "Paneles", icon: LayoutDashboard, words: "dashboard gráficos cuadro de mando" },
  { to: "/kpis", label: "KPI", icon: Gauge, words: "indicadores métricas fórmula" },
  { to: "/alerts", label: "Alertas", icon: Bell, words: "riesgos avisos tempranos reglas" },
  { to: "/routines", label: "Rutinas", icon: CalendarClock, words: "automatizaciones programado reglas" },
];

export const SETTINGS: Place = {
  to: "/settings",
  label: "Ajustes",
  icon: Settings,
  words: "personas cuenta contraseña tema calendario mcp conectar",
};
