// Cuentas de calendario del plan. El servidor manda; esto solo adelanta en pantalla lo que
// va a pasar mientras se arrastra una barra.
import { addDays, addWorkdays, daysBetween, toDay, weekdayOf } from "./dates";

export interface Range {
  start: string;
  end: string;
}

type Holidays = ReadonlySet<string>;

export const isWorkday = (iso: string, holidays: Holidays) => weekdayOf(iso) < 5 && !holidays.has(iso);

/** El primer día laborable a partir de `iso`, hacia delante o hacia atrás. */
export function toWorkday(iso: string, holidays: Holidays, step: 1 | -1 = 1): string {
  let day = iso;
  while (!isWorkday(day, holidays)) day = addDays(day, step);
  return day;
}

/** Días laborables entre dos fechas, contando las dos. */
export function workdaysIn({ start, end }: Range, holidays: Holidays): number {
  let count = 0;
  for (let day = start, left = daysBetween(start, end); left >= 0; day = addDays(day, 1), left -= 1) {
    if (isWorkday(day, holidays)) count += 1;
  }
  return count;
}

/** Mueve una tarea sin cambiar lo que dura en días de trabajo. */
export function moveRange(range: Range, days: number, holidays: Holidays): Range {
  if (days === 0) return range;
  const length = Math.max(1, workdaysIn(range, holidays));
  const start = toWorkday(addDays(range.start, days), holidays, days < 0 ? -1 : 1);
  return { start, end: addWorkdays(start, length - 1, holidays) };
}

/** Alarga o acorta por uno de los extremos; nunca queda por debajo de un día. */
export function resizeRange(range: Range, edge: "start" | "end", days: number, holidays: Holidays): Range {
  if (edge === "end") {
    const end = toWorkday(addDays(range.end, days), holidays, -1);
    return { start: range.start, end: toDay(end) < toDay(range.start) ? range.start : end };
  }
  const start = toWorkday(addDays(range.start, days), holidays);
  return { start: toDay(start) > toDay(range.end) ? range.end : start, end: range.end };
}
