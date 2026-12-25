// Las cifras se escriben igual que en los informes: es el mismo formato que
// `backend/app/formatting.py`, y `format.test.ts` comprueba que no se separan.
import { daysBetween, toDay, weekdayOf } from "./dates";

export const NBSP = "\u00a0";

const MONTHS = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
] as const;
export const WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"] as const;
const SYMBOLS: Record<string, string> = { EUR: "€", USD: "US$", GBP: "£", MXN: "MXN", COP: "COP", PEN: "S/" };

const formats = new Map<number, Intl.NumberFormat>();

/** 1234,5 · 12.345 (el punto de millar solo aparece a partir de cinco cifras). */
export function number(value: number, decimals = 0): string {
  let format = formats.get(decimals);
  if (!format) {
    format = new Intl.NumberFormat("es-ES", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
      signDisplay: "negative",
    });
    formats.set(decimals, format);
  }
  // Como texto se redondea el decimal escrito y no su aproximación binaria: 1,005 → 1,01.
  return format.format(String(value) as `${number}`);
}

/** Quita los decimales que no aportan: 62,0 → 62. */
function trim(value: number, decimals: number): string {
  const text = number(value, decimals);
  return decimals && /,0+$/.test(text) ? number(value, 0) : text;
}

export function symbol(currency: string | null | undefined): string {
  return SYMBOLS[currency || "EUR"] ?? (currency || "EUR");
}

export function money(value: number, currency?: string | null): string {
  return `${number(value)}${NBSP}${symbol(currency)}`;
}

/** Cifra con su unidad. Sin dato se escribe «sin datos», nunca un cero. */
export function quantity(value: number | null | undefined, unit: string, currency?: string | null): string {
  if (value === null || value === undefined) return "sin datos";
  switch (unit) {
    case "pct":
      return `${trim(value, 1)}${NBSP}%`;
    case "chance":
      return chance(value);
    case "points":
      return `${trim(value, 1)}${NBSP}${Math.abs(value) === 1 ? "punto" : "puntos"}`;
    case "ratio":
      return number(value, 2);
    case "currency":
      return money(value, currency);
    case "hours":
      return `${trim(value, 0)}${NBSP}h`;
    case "days":
      return `${trim(value, 1)}${NBSP}${Math.abs(value) === 1 ? "día" : "días"}`;
    default:
      return trim(value, 1);
  }
}

/** Cifra abreviada para ejes y etiquetas: «1,2 M€», «320 mil €», «45 %». */
export function compact(value: number, unit: string, currency?: string | null): string {
  if (!["currency", "hours", "count", "number"].includes(unit) || Math.abs(value) < 10_000) {
    return quantity(value, unit, currency);
  }
  const suffix = unit === "currency" ? symbol(currency) : unit === "hours" ? "h" : "";
  if (Math.abs(value) >= 1_000_000) {
    const joined = suffix === "€" ? "M" : suffix ? `M${NBSP}` : "M";
    return `${trim(value / 1_000_000, 1)}${NBSP}${joined}${suffix}`;
  }
  return `${trim(value / 1000, 0)}${NBSP}mil${suffix ? NBSP : ""}${suffix}`;
}

/** Probabilidad en porcentaje: lo que sale en todas las muestras tampoco es seguro. */
export function chance(value: number | null | undefined): string {
  if (value === null || value === undefined) return "sin datos";
  if (value >= 99.5) return `más del 99${NBSP}%`;
  if (value >= 0 && value < 0.5) return `menos del 1${NBSP}%`;
  return `${number(value)}${NBSP}%`;
}

/** «del 97 %», pero «de más del 99 %». */
export const of = (text: string) =>
  /^[-\d]/.test(text) && text.endsWith("%") ? `del ${text}` : `de ${text}`;

export const daysText = (count: number) => quantity(count, "days");

export function signed(value: number, unit: string, currency?: string | null): string {
  const text = quantity(value, unit, currency);
  return value > 0 ? `+${text}` : text;
}

/** Variación. La de un porcentaje son puntos: «+3 %» podría leerse como relativa. */
export function change(value: number, unit: string, currency?: string | null): string {
  if (unit === "chance") return signed(Math.sign(value) * Math.round(Math.abs(value)), "points");
  return signed(value, unit === "pct" ? "points" : unit, currency);
}

function parts(iso: string): [year: string, month: string, day: number] {
  return [iso.slice(0, 4), MONTHS[Number(iso.slice(5, 7)) - 1] ?? "", Number(iso.slice(8, 10))];
}

export function shortDate(iso: string): string {
  const [year, month, day] = parts(iso);
  return `${day}${NBSP}${month.slice(0, 3)}${NBSP}${year}`;
}

export function dayMonth(iso: string): string {
  const [, month, day] = parts(iso);
  return `${day}${NBSP}${month.slice(0, 3)}`;
}

export function monthYear(iso: string): string {
  const [year, month] = parts(iso);
  return `${month.slice(0, 3)}${NBSP}${year}`;
}

export function monthName(iso: string): string {
  return parts(iso)[1];
}

export function longDate(iso: string): string {
  const [year, month, day] = parts(iso);
  return `${day} de ${month} de ${year}`;
}

export function weekday(iso: string): string {
  return WEEKDAYS[weekdayOf(iso)] ?? "";
}

/** «hoy», «mañana», «el jueves», «en 12 días», «hace 3 días». */
export function relativeDay(iso: string, from: string): string {
  const days = toDay(iso) - toDay(from);
  if (days === 0) return "hoy";
  if (days === 1) return "mañana";
  if (days === -1) return "ayer";
  if (days > 1 && days < 7) return `el ${weekday(iso)}`;
  const count = Math.abs(days);
  return days > 0 ? `en ${count} días` : `hace ${count} días`;
}

/** La fecha que se enseña en una lista: el año solo se dice si pudiera haber dudas. */
export function nearDate(iso: string, from: string): string {
  const isNear = Math.abs(daysBetween(from, iso)) <= 240;
  return isNear || iso.slice(0, 4) === from.slice(0, 4) ? dayMonth(iso) : shortDate(iso);
}

/** Momento local de una marca de tiempo del servidor. */
export function localDate(instant: string): string {
  const at = new Date(instant);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
}

export function clock(instant: string): string {
  const at = new Date(instant);
  return `${at.getHours()}:${String(at.getMinutes()).padStart(2, "0")}`;
}

export function moment(instant: string): string {
  return `${shortDate(localDate(instant))}, ${clock(instant)}`;
}

/** «mañana a las 8:00», «el lunes a las 8:00», «el 19 dic a las 7:12». */
export function dayAndTime(instant: string, from = localDate(new Date().toISOString())): string {
  const day = localDate(instant);
  const ahead = toDay(day) - toDay(from);
  const name = ahead >= -1 && ahead < 7 ? relativeDay(day, from) : `el ${nearDate(day, from)}`;
  const time = clock(instant);
  return `${name} a ${/^1:/.test(time) ? "la" : "las"}${NBSP}${time}`;
}

export const capital = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

/** «ahora», «hace 5 min», «hace 3 h», «ayer, 9:30», «12 nov». */
export function ago(instant: string, now = Date.now()): string {
  const minutes = Math.floor((now - Date.parse(instant)) / 60_000);
  if (minutes < 1) return "ahora";
  if (minutes < 60) return `hace ${minutes}${NBSP}min`;
  if (minutes < 60 * 12) return `hace ${Math.floor(minutes / 60)}${NBSP}h`;
  const day = localDate(instant);
  const current = localDate(new Date(now).toISOString());
  const days = toDay(current) - toDay(day);
  if (days === 0) return `hoy, ${clock(instant)}`;
  if (days === 1) return `ayer, ${clock(instant)}`;
  return nearDate(day, current);
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${number(count)} ${count === 1 ? one : many}`;
}

/** «Ana, Luis y Marta»; delante de «i» la conjunción es «e». */
export function listed(items: readonly string[]): string {
  if (items.length < 2) return items[0] ?? "";
  const last = items[items.length - 1] ?? "";
  const and = /^h?i(?![aeou])/i.test(last) ? "e" : "y";
  return `${items.slice(0, -1).join(", ")} ${and} ${last}`;
}

export function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${number(Math.max(1, bytes / 1024))}${NBSP}KB`;
  return `${number(bytes / 1024 / 1024, 1)}${NBSP}MB`;
}

export function initials(name: string): string {
  const words = name.trim().split(/\s+/);
  return (
    (words[0]?.[0] ?? "") + (words.length > 1 ? (words[words.length - 1]?.[0] ?? "") : "")
  ).toUpperCase();
}

/** Sin tildes ni mayúsculas, para buscar. */
export function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

/** Lo que contiene el texto, con lo que empieza por él delante: «mar» es Marcos antes que Santamaría. */
export function bestMatches<T>(items: readonly T[], query: string, textOf: (item: T) => string): T[] {
  const wanted = fold(query.trim());
  const rank = (item: T) => {
    const text = fold(textOf(item));
    return text.startsWith(wanted) ? 0 : text.includes(` ${wanted}`) ? 1 : text.includes(wanted) ? 2 : 3;
  };
  return items
    .map((item) => ({ item, at: rank(item) }))
    .filter(({ at }) => at < 3)
    .sort((a, b) => a.at - b.at)
    .map(({ item }) => item);
}
