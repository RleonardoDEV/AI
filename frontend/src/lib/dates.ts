// Las fechas del plan son días de calendario («2026-12-24»), sin hora ni zona. Se operan
// como números de día: pasarlas por `Date` local movería alguna un día al cambiar la hora.

const DAY = 86_400_000;

export function toDay(iso: string): number {
  return Math.round(Date.parse(`${iso.slice(0, 10)}T00:00:00Z`) / DAY);
}

export function fromDay(day: number): string {
  return new Date(Math.round(day) * DAY).toISOString().slice(0, 10);
}

/** El día de hoy donde está la persona. Para el plan manda `as_of`, que viene del servidor. */
export function today(): string {
  const now = new Date();
  return fromDay((now.getTime() - now.getTimezoneOffset() * 60_000) / DAY - 0.5);
}

export function addDays(iso: string, days: number): string {
  return fromDay(toDay(iso) + days);
}

export function daysBetween(from: string, to: string): number {
  return toDay(to) - toDay(from);
}

/** 0 = lunes … 6 = domingo. */
export function weekdayOf(iso: string): number {
  return (((toDay(iso) + 3) % 7) + 7) % 7;
}

export function startOfWeek(iso: string): string {
  return addDays(iso, -weekdayOf(iso));
}

export function startOfMonth(iso: string): string {
  return `${iso.slice(0, 7)}-01`;
}

export function addMonths(iso: string, months: number): string {
  const [year = 0, month = 1, day = 1] = iso.slice(0, 10).split("-").map(Number);
  const last = new Date(Date.UTC(year, month + months, 0)).getUTCDate();
  return new Date(Date.UTC(year, month - 1 + months, Math.min(day, last))).toISOString().slice(0, 10);
}

/** Suma días laborables: sábados, domingos y festivos no cuentan. */
export function addWorkdays(iso: string, count: number, holidays: ReadonlySet<string> = new Set()): string {
  let day = iso;
  const step = count < 0 ? -1 : 1;
  for (let left = Math.abs(count); left > 0; ) {
    day = addDays(day, step);
    if (weekdayOf(day) < 5 && !holidays.has(day)) left -= 1;
  }
  return day;
}
