import type { RoutineIn, RoutineOut } from "@/api/schema";
import { parseNumber, writeNumber } from "@/ui/form";

type Trigger = RoutineIn["trigger"];
type Action = RoutineIn["action"];
export type TriggerKind = Trigger["kind"] & string;
export type ActionKind = Action["kind"] & string;
export type Recipient = "me" | "lead" | "owner" | "team";

/** Una rutina a medio escribir: todo lo que se ha tocado, aunque ahora no se use. */
export interface Draft {
  trigger: TriggerKind;
  every: "day" | "week" | "month";
  weekday: string;
  day: string;
  at: string;
  days: string;
  level: "YELLOW" | "ORANGE" | "RED";
  kpi: string;
  op: "below" | "above";
  value: string;
  project_id: string;
  action: ActionKind;
  to: Recipient;
  message: string;
  template: string;
  title: string;
  owner: string;
  due_in: string;
}

export const EMPTY: Draft = {
  trigger: "calendar",
  every: "week",
  weekday: "0",
  day: "1",
  at: "08:00",
  days: "3",
  level: "ORANGE",
  kpi: "",
  op: "below",
  value: "",
  project_id: "",
  action: "notify",
  to: "me",
  message: "",
  template: "weekly",
  title: "",
  owner: "",
  due_in: "5",
};

export function draftOf({
  trigger,
  action,
  project,
}: Pick<RoutineOut, "trigger" | "action"> & { project?: RoutineOut["project"] }): Draft {
  const draft: Draft = { ...EMPTY, project_id: project?.id ?? "" };
  switch (trigger.kind) {
    case "health":
      Object.assign(draft, { trigger: "health", level: trigger.level ?? draft.level });
      break;
    case "kpi":
      Object.assign(draft, {
        trigger: "kpi",
        kpi: trigger.kpi,
        op: trigger.op,
        value: writeNumber(trigger.value),
      });
      break;
    case "blocked":
    case "overdue":
    case "due":
    case "undecided":
      Object.assign(draft, { trigger: trigger.kind, days: String(trigger.days ?? 3) });
      break;
    default:
      Object.assign(draft, {
        trigger: "calendar",
        every: trigger.every ?? draft.every,
        weekday: String(trigger.weekday ?? 0),
        day: String(trigger.day ?? 1),
        at: trigger.at ?? draft.at,
      });
  }
  switch (action.kind) {
    case "report":
      Object.assign(draft, { action: "report", template: action.template, to: action.to ?? "me" });
      break;
    case "task":
      Object.assign(draft, {
        action: "task",
        title: action.title,
        owner: action.owner ?? "",
        due_in: String(action.due_in ?? 5),
      });
      break;
    default:
      Object.assign(draft, { action: "notify", to: action.to ?? "me", message: action.message ?? "" });
  }
  return draft;
}

const ITEMS: readonly string[] = ["blocked", "overdue", "due", "undecided"];

/** A quién se puede avisar: «cada responsable» solo existe si se mira algo con responsable. */
export function recipientsOf(draft: Draft): Recipient[] {
  if (draft.action === "task") return [];
  return draft.action === "notify" && ITEMS.includes(draft.trigger)
    ? ["me", "lead", "owner", "team"]
    : ["me", "lead", "team"];
}

export function needsProject(draft: Draft): boolean {
  if (draft.action === "task") return true;
  const isForOthers = draft.to === "lead" || draft.to === "team";
  return isForOthers && (draft.trigger === "calendar" || draft.action === "report");
}

/** Al cambiar una pieza, las que ya no encajan con ella vuelven a algo posible. */
export function change(draft: Draft, patch: Partial<Draft>): Draft {
  const next = { ...draft, ...patch };
  const allowed = recipientsOf(next);
  return allowed.length && !allowed.includes(next.to) ? { ...next, to: "me" } : next;
}

/** Qué falta, por cada hueco. Vacío = se puede guardar. */
export function problemsOf(draft: Draft): Partial<Record<keyof Draft, string>> {
  const problems: Partial<Record<keyof Draft, string>> = {};
  const whole = (text: string, low: number, high: number) => {
    const value = parseNumber(text);
    return value !== null && Number.isInteger(value) && value >= low && value <= high;
  };
  if (draft.trigger === "calendar" && !/^\d{2}:\d{2}$/.test(draft.at)) problems.at = "Elige la hora.";
  if (ITEMS.includes(draft.trigger) && !whole(draft.days, 0, 90)) {
    problems.days = "Los días van de 0 a 90.";
  }
  if (draft.trigger === "kpi") {
    if (!draft.kpi) problems.kpi = "Elige el KPI.";
    else if (parseNumber(draft.value) === null) problems.value = "Escribe el valor que marca el límite.";
  }
  if (needsProject(draft) && !draft.project_id) {
    problems.project_id =
      draft.action === "task"
        ? "Elige en qué proyecto se crea la tarea."
        : "Para avisar a otras personas, elige un proyecto.";
  }
  if (draft.action === "notify" && draft.trigger === "calendar" && !draft.message.trim()) {
    problems.message = "Escribe qué dirá el aviso.";
  }
  if (draft.action === "report" && !draft.template) problems.template = "Elige el informe.";
  if (draft.action === "task") {
    if (!draft.title.trim()) problems.title = "Escribe la tarea.";
    if (!whole(draft.due_in, 0, 60)) problems.due_in = "El plazo va de 0 a 60 días.";
  }
  return problems;
}

function triggerOf(draft: Draft): Trigger {
  switch (draft.trigger) {
    case "calendar":
      return {
        kind: "calendar",
        every: draft.every,
        weekday: Number(draft.weekday),
        day: Number(draft.day),
        at: draft.at,
      };
    case "health":
      return { kind: "health", level: draft.level };
    case "kpi":
      return { kind: "kpi", kpi: draft.kpi, op: draft.op, value: parseNumber(draft.value) ?? 0 };
    default:
      return { kind: draft.trigger, days: parseNumber(draft.days) ?? 0 };
  }
}

function actionOf(draft: Draft): Action {
  switch (draft.action) {
    case "report":
      return { kind: "report", template: draft.template, to: draft.to === "owner" ? "me" : draft.to };
    case "task":
      return {
        kind: "task",
        title: draft.title.trim(),
        owner: draft.owner.trim() || null,
        due_in: parseNumber(draft.due_in) ?? 5,
      };
    default:
      return { kind: "notify", to: draft.to, message: draft.message.trim() || null };
  }
}

export function bodyOf(draft: Draft, name: string | null, is_enabled: boolean): RoutineIn {
  return {
    name,
    project_id: draft.project_id || null,
    trigger: triggerOf(draft),
    action: actionOf(draft),
    is_enabled,
  };
}
