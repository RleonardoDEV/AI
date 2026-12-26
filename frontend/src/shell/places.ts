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
  words: "configuración preferencias opciones",
};

export interface Section extends Omit<Place, "icon"> {
  /** Es de todo el espacio: solo para administración. */
  isShared?: boolean;
}

export const SECTIONS: readonly Section[] = [
  {
    to: "/settings",
    label: "Tu cuenta",
    words: "nombre contraseña tema oscuro dispositivos sesiones",
    end: true,
  },
  {
    to: "/settings/connect",
    label: "Conectar otras aplicaciones",
    words: "mcp claves calendario google outlook claude cursor",
  },
  { to: "/settings/links", label: "Enlaces públicos", words: "compartidos informes caducidad" },
  {
    to: "/settings/workspace",
    label: "Espacio",
    words: "moneda jornada festivos laborables",
    isShared: true,
  },
  { to: "/settings/people", label: "Personas", words: "invitar usuarios permisos roles", isShared: true },
  { to: "/settings/activity", label: "Actividad", words: "auditoría registro historial", isShared: true },
];

/** Los apartados de los ajustes que puede abrir cada cual. Lo propio, primero. */
export const sectionsFor = (isAdmin: boolean): readonly Section[] =>
  SECTIONS.filter((section) => isAdmin || !section.isShared);
