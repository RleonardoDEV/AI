// Las mismas escalas que `backend/app/reports/plot.py`: un gráfico no cambia de
// forma al pasar de la pantalla al PDF.
import type { Category } from "@/api/schema";
import { toDay } from "@/lib/dates";
import { compact } from "@/lib/format";

export interface Scale {
  (value: number): number;
  low: number;
  high: number;
  ticks: number[];
}

export function linear(low: number, high: number, start: number, end: number, ticks: number[] = []): Scale {
  const span = high - low || 1;
  const at = (value: number) => start + ((value - low) / span) * (end - start);
  return Object.assign(at, { low, high, ticks });
}

function niceStep(span: number, count: number): number {
  const raw = span / Math.max(count, 1);
  const power = 10 ** Math.floor(Math.log10(raw));
  for (const factor of [1, 2, 2.5, 5, 10]) {
    if (raw <= factor * power * 1.0001) return factor * power;
  }
  return 10 * power;
}

/** Si una marca se puede escribir tal cual: «23 mil» para 22.500 dice lo que no es. */
function isExact(value: number, unit: string): boolean {
  const size = Math.abs(value);
  const isShort = size >= 10_000 && ["currency", "hours", "count", "number"].includes(unit);
  const finest = isShort
    ? size >= 1_000_000
      ? 100_000
      : 1000
    : ({ ratio: 0.01, pct: 0.1, points: 0.1, number: 0.1 }[unit] ?? 1);
  return Math.abs(value / finest - Math.round(value / finest)) < 1e-6;
}

/** Marcas redondas. Las barras parten siempre de cero; una línea, solo si le conviene. */
export function valueScale(
  values: readonly number[],
  start: number,
  end: number,
  { isFromZero = false, count = 4, unit = null as string | null } = {},
): Scale {
  let low = values.length ? Math.min(...values) : 0;
  let high = values.length ? Math.max(...values) : 0;
  const top = high;
  if (isFromZero || (low >= 0 && low < 0.4 * high)) {
    low = Math.min(low, 0);
    high = Math.max(high, 0);
  }
  if (low === high) {
    if (isFromZero || high >= 0) [low, high] = [0, high || 1];
    else high = 0;
  }
  for (let step = niceStep(high - low, count); ; step = niceStep(step * 1.01, 1)) {
    const first = Math.floor(low / step + 1e-9) * step;
    let last = Math.ceil(high / step - 1e-9) * step;
    if ((unit === "pct" || unit === "chance") && top <= 100) last = Math.min(last, 100);
    const marks = Math.floor((last - first) / step + 1e-6);
    const ticks = Array.from({ length: marks + 1 }, (_, index) => Number((first + step * index).toFixed(10)));
    if (ticks.every((tick) => isExact(tick, unit ?? "number"))) return linear(first, last, start, end, ticks);
  }
}

/**
 * Dónde cae cada punto: las fechas, según los días que hay entre ellas; lo demás, a pasos iguales.
 * Un solo punto va en el centro.
 */
export function spread(categories: readonly Category[], left: number, right: number): number[] {
  const count = categories.length;
  if (count < 2) return categories.map(() => (left + right) / 2);
  let at = categories.map((item) => (item.date ? toDay(item.date) : Number.NaN));
  if (!at.every((day, index) => !index || day > (at[index - 1] ?? 0))) at = at.map((_, index) => index);
  const [first, last] = [at[0] ?? 0, at[count - 1] ?? 1];
  return at.map((place) => left + ((right - left) * (place - first)) / (last - first));
}

/** Una posición entre puntos: 2,5 está a medio camino entre el tercero y el cuarto. */
export function between(xs: readonly number[]): (value: number) => number {
  return (value) => {
    const index = Math.min(Math.max(Math.floor(value), 0), Math.max(xs.length - 2, 0));
    const from = xs[index] ?? 0;
    return from + ((xs[index + 1] ?? from) - from) * (value - index);
  };
}

/** Marca de un eje. El 0 y el 100 % de una escala no afirman nada. */
export function tickText(value: number, unit: string | null | undefined, currency?: string): string {
  return compact(value, unit === "chance" ? "pct" : (unit ?? "number"), currency);
}

export function valueText(value: number, unit: string | null | undefined, currency?: string): string {
  return compact(value, unit ?? "number", currency);
}
