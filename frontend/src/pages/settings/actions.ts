// El registro de actividad guarda claves, no frases. Aquí se convierten en algo que se lee.
import type { ActivityOut } from "@/api/schema";
import { listed, number, plural, shortDate } from "@/lib/format";

type Detail = ActivityOut["detail"];
type NameOf = (id: unknown) => string | null;
type Say = (detail: Detail, nameOf: NameOf) => string;

const FIELDS: Record<string, string> = {
  absences: "ausencias",
  actual_amount: "gasto",
  actual_end: "fin real",
  actual_hours: "horas reales",
  actual_start: "inicio real",
  allocation_pct: "dedicación",
  allow_sharing: "enlaces públicos",
  blocked_reason: "motivo del bloqueo",
  category: "categoría",
  checklist: "lista de pasos",
  client: "cliente",
  closed_on: "fecha de cierre",
  code: "código",
  currency: "moneda",
  depends_on: "dependencias",
  description: "descripción",
  detail: "descripción",
  due_date: "fecha límite",
  ends_on: "plazo",
  estimated_hours: "horas previstas",
  holidays: "festivos",
  impact: "impacto",
  impact_cost: "coste",
  impact_days: "días de impacto",
  is_active: "acceso",
  item: "concepto",
  key_resource: "persona clave",
  manager: "quién dirige",
  milestone: "hito",
  mitigation: "mitigación",
  name: "nombre",
  owner: "responsable",
  owner_id: "responsable",
  phase: "fase",
  planned_amount: "presupuesto",
  planned_end: "fin previsto",
  planned_hours: "horas previstas",
  planned_start: "inicio previsto",
  position: "orden",
  priority: "prioridad",
  probability: "probabilidad",
  progress_pct: "avance",
  project_ids: "proyectos",
  results: "resultados",
  role: "rol",
  severity: "gravedad",
  start_date: "inicio",
  starts_on: "inicio",
  status: "estado",
  target_end: "fecha comprometida",
  title: "título",
  tolerance_workdays: "margen de retraso",
  tracks_register: "registro",
};

const FORMATS: Record<string, string> = {
  pdf: "PDF",
  pptx: "PowerPoint",
  docx: "Word",
  xlsx: "Excel",
  html: "HTML",
};

function changes({ fields }: Detail): string {
  if (!Array.isArray(fields)) return "";
  const names = [
    ...new Set(fields.map((field) => FIELDS[String(field)]).filter((name) => name !== undefined)),
  ];
  return names.length ? `: ${listed(names)}` : "";
}

const count = (value: unknown) => (Array.isArray(value) ? value.length : Number(value) || 0);
const on = ({ key }: Detail) => (key ? ` ${String(key)}` : "");
const withName = (id: unknown, nameOf: NameOf) => nameOf(id) ?? "una persona";

/** Alta, cambio y baja de una misma cosa: «ha creado la tarea F3». */
function thing(name: string, more: Record<string, Say> = {}): Record<string, Say> {
  return {
    created: (detail) => `ha creado ${name}${on(detail)}`,
    updated: (detail) => `ha cambiado ${name}${on(detail)}${changes(detail)}`,
    deleted: (detail) => `ha borrado ${name}${on(detail)}`,
    ...more,
  };
}

const SAY: Record<string, Record<string, Say>> = {
  session: {
    opened: ({ client }) => (client === "native" ? "ha entrado desde la aplicación" : "ha entrado"),
  },
  password: { changed: () => "ha cambiado su contraseña" },
  account: { linked: () => "ha unido su cuenta de Microsoft" },
  user: {
    joined: () => "ha entrado por primera vez, con un rol dado en Entra ID",
    invited: ({ target }, nameOf) => `ha creado un enlace de entrada para ${withName(target, nameOf)}`,
    updated: (detail, nameOf) =>
      `ha cambiado la cuenta de ${withName(detail.target, nameOf)}${changes(detail)}`,
  },
  workspace: { updated: (detail) => `ha cambiado los ajustes del espacio${changes(detail)}` },
  token: {
    created: ({ kind }) =>
      kind === "calendar" ? "ha conectado un calendario" : "ha creado una clave para un asistente de IA",
    deleted: ({ kind }) =>
      kind === "calendar" ? "ha desconectado un calendario" : "ha borrado una clave de un asistente de IA",
  },
  project: {
    created: ({ tasks }) =>
      `ha creado el proyecto${count(tasks) ? ` con ${plural(count(tasks), "tarea")}` : ""}`,
    updated: (detail) => `ha cambiado los datos del proyecto${changes(detail)}`,
    archived: () => "ha archivado el proyecto",
    restored: () => "ha recuperado el proyecto",
    deleted: ({ code }) => `ha borrado el proyecto${code ? ` ${String(code)}` : ""}`,
    imported: () => "ha importado un Excel",
    shared: ({ target }, nameOf) => `ha compartido el proyecto con ${withName(target, nameOf)}`,
    unshared: ({ target }, nameOf) => `ha dejado de compartir el proyecto con ${withName(target, nameOf)}`,
  },
  task: thing("la tarea", {
    created: (detail) =>
      detail.routine_id
        ? `ha creado la tarea${on(detail)} con una rutina`
        : `ha creado la tarea${on(detail)}`,
    updated: (detail) =>
      detail.count
        ? `ha cambiado ${plural(count(detail.count), "tarea")} a la vez`
        : `ha cambiado la tarea${on(detail)}${changes(detail)}`,
  }),
  risk: thing("el riesgo"),
  register: thing("la entrada del registro"),
  resource: {
    created: () => "ha añadido a una persona al equipo",
    updated: (detail) => `ha cambiado los datos de una persona del equipo${changes(detail)}`,
    deleted: () => "ha quitado a una persona del equipo",
  },
  budget: thing("una partida del presupuesto"),
  comment: { added: (detail) => `ha comentado en${on(detail) || " una ficha"}` },
  baseline: thing("una línea base", {
    created: () => "ha guardado una línea base",
    restored: () => "ha devuelto el plan a una línea base",
  }),
  plan: {
    replanned: ({ moved }) => `ha aplicado un reajuste que mueve ${plural(count(moved), "tarea")}`,
  },
  minutes: {
    applied: ({ created, updated }) =>
      `ha aplicado un acta: ${plural(count(created), "alta")} y ${plural(count(updated), "cambio")}`,
  },
  document: {
    added: ({ flagged }) =>
      flagged
        ? "ha añadido un documento con texto que parece dar órdenes a la IA"
        : "ha añadido un documento",
    deleted: () => "ha borrado un documento",
  },
  report: thing("un informe", {
    closed: () => "ha cerrado un informe",
    reopened: () => "ha vuelto a abrir un informe",
    written: () => "ha redactado parte de un informe con el copiloto",
    exported: ({ format }) => `ha descargado un informe en ${FORMATS[String(format)] ?? String(format)}`,
    shared: ({ days, has_code }) =>
      `ha creado un enlace público a un informe, para ${number(Number(days))} días${has_code ? " y con código" : ""}`,
    unshared: () => "ha borrado un enlace público a un informe",
  }),
  goal: thing("un objetivo", {
    measured: ({ results }) => `ha anotado ${plural(count(results) || 1, "valor", "valores")} de un objetivo`,
    closed: () => "ha cerrado un objetivo",
    reopened: () => "ha vuelto a abrir un objetivo",
  }),
  dashboard: thing("un panel"),
  kpi: {
    created: () => "ha creado un KPI",
    updated: () => "ha cambiado un KPI",
    deleted: () => "ha borrado un KPI",
  },
  alert: {
    acknowledged: () => "ha marcado una alerta como vista",
    resolved: () => "ha dado por resuelta una alerta",
    reopened: () => "ha vuelto a abrir una alerta",
    muted: ({ until }) => `ha silenciado una alerta${until ? ` hasta el ${shortDate(String(until))}` : ""}`,
    unmuted: () => "ha quitado el silencio de una alerta",
  },
  routine: thing("una rutina", {
    paused: () => "ha pausado una rutina",
    resumed: () => "ha reactivado una rutina",
  }),
  assistant: { asked: () => "ha preguntado al copiloto" },
};

/** Qué ha pasado, para leerlo detrás del nombre de quien lo hizo. */
export function sayWhat({ action, detail }: Pick<ActivityOut, "action" | "detail">, nameOf: NameOf): string {
  const [subject = "", verb = ""] = action.split(".");
  const say = SAY[subject]?.[verb];
  // Una versión más nueva del servidor puede registrar cosas que esta no conoce.
  return say ? say(detail, nameOf) : `ha hecho un cambio (${action})`;
}

/** Dónde se ve lo que cambió, si sigue existiendo. */
export function whereOf({ action, detail, project_id }: ActivityOut): string | null {
  if (!project_id) return null;
  const base = `/projects/${project_id}`;
  const [subject, verb] = action.split(".");
  if (detail.key && verb !== "deleted") {
    // Un comentario dice de qué tipo es la ficha en la que está.
    const kind = subject === "comment" ? detail.target : subject;
    const tab = kind === "task" ? "plan" : "register";
    return `${base}/${tab}?item=${encodeURIComponent(String(detail.key))}`;
  }
  return base;
}
