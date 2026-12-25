// Las mismas escalas que `backend/app/reports/plot.py`: un gráfico no cambia de
// forma al pasar de la pantalla al PDF.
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
  let step = niceStep(high - low, count);
  if ((unit === "count" || unit === "days") && step < 1) step = 1;
  const first = Math.floor(low / step + 1e-9) * step;
  let last = Math.ceil(high / step - 1e-9) * step;
  if ((unit === "pct" || unit === "chance") && top <= 100) last = Math.min(last, 100);
  const ticks: number[] = [];
  for (let value = first; value <= last + step * 1e-6; value += step) ticks.push(Number(value.toFixed(10)));
  return linear(first, last, start, end, ticks);
}

/** Marca de un eje. El 0 y el 100 % de una escala no afirman nada. */
export function tickText(value: number, unit: string | null | undefined, currency?: string): string {
  return compact(value, unit === "chance" ? "pct" : (unit ?? "number"), currency);
}

export function valueText(value: number, unit: string | null | undefined, currency?: string): string {
  return compact(value, unit ?? "number", currency);
}
