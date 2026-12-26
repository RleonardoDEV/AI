import type { ScheduledTaskOut, ScheduleOut, TaskOut } from "@/api/schema";
import { toDay } from "@/lib/dates";
import { fold } from "@/lib/format";
import type { Range } from "@/lib/plan";
import type { Option } from "@/ui/form";

/** Una tarea con lo que dice de ella el cálculo del cronograma. */
export interface Item {
  task: TaskOut;
  /** No está en las canceladas: no cuentan para el cálculo. */
  plan: ScheduledTaskOut | undefined;
  isOpen: boolean;
  /** Días de retraso que se prevén, o que ya hubo. */
  slip: number;
}

export interface Group {
  phase: string;
  items: Item[];
}

export const NO_PHASE = "Sin fase";

export function itemsOf(tasks: readonly TaskOut[], schedule: ScheduleOut): Item[] {
  const plans = new Map(schedule.tasks.map((plan) => [plan.key, plan]));
  return tasks.map((task) => {
    const plan = plans.get(task.key);
    return {
      task,
      plan,
      isOpen: task.status !== "DONE" && task.status !== "CANCELLED",
      slip: plan?.slip_days ?? 0,
    };
  });
}

export interface Filter {
  text: string;
  owner: string;
  show: string;
}

export const NOBODY = "-";
export const SHOW: readonly Option[] = [
  { value: "open", label: "Sin terminar" },
  { value: "late", label: "Con retraso" },
  { value: "critical", label: "Ruta crítica" },
  { value: "blocked", label: "Bloqueadas" },
  { value: "milestone", label: "Hitos" },
];

export function filtered(items: readonly Item[], { text, owner, show }: Filter): Item[] {
  const words = fold(text).split(/\s+/).filter(Boolean);
  return items.filter(({ task, plan, isOpen, slip }) => {
    if (owner && (owner === NOBODY ? task.owner !== null : task.owner !== owner)) return false;
    if (show === "open" && !isOpen) return false;
    if (show === "late" && !(isOpen && slip > 0)) return false;
    if (show === "critical" && !plan?.critical) return false;
    if (show === "blocked" && task.status !== "BLOCKED") return false;
    if (show === "milestone" && !task.milestone) return false;
    if (!words.length) return true;
    const where = fold(`${task.key} ${task.title} ${task.owner ?? ""} ${task.phase ?? ""}`);
    return words.every((word) => where.includes(word));
  });
}

/** Las fases en el orden en que aparecen en el plan. */
export function grouped(items: readonly Item[]): Group[] {
  const groups = new Map<string, Item[]>();
  for (const item of items) {
    const phase = item.task.phase ?? NO_PHASE;
    const group = groups.get(phase);
    if (group) group.push(item);
    else groups.set(phase, [item]);
  }
  return [...groups].map(([phase, own]) => ({ phase, items: own }));
}

/**
 * Los días que ocupa una tarea en el cronograma: lo planificado o, si ya se hizo, lo que de
 * verdad ocupó. Sin nada de eso, lo que se deduce de las que van delante; y si tampoco se
 * puede, nada: un día inventado parecería un compromiso.
 */
export function rangeOf({ task, plan }: Item): Range | null {
  if (task.status === "DONE" && task.actual_end) {
    return { start: task.actual_start ?? task.actual_end, end: task.actual_end };
  }
  const start = task.planned_start ?? task.planned_end;
  const end = task.planned_end ?? task.planned_start;
  if (start && end) return { start, end };
  return plan && !plan.supposed ? { start: plan.start, end: plan.finish } : null;
}

/** De la primera a la última fecha del plan de un grupo de tareas. */
export function spanOf(items: readonly Item[]): { start: string; end: string } | null {
  const dates = items.flatMap(({ task }) =>
    [task.planned_start, task.planned_end].filter((date): date is string => Boolean(date)),
  );
  if (!dates.length) return null;
  return {
    start: dates.reduce((a, b) => (toDay(a) <= toDay(b) ? a : b)),
    end: dates.reduce((a, b) => (toDay(a) >= toDay(b) ? a : b)),
  };
}
