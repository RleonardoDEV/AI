// De las fechas de fin simuladas a gráficos: dónde caen y cuánta probabilidad se acumula.
import type { ChartData, DateBinOut } from "@/api/schema";
import { fromDay, toDay } from "@/lib/dates";
import { dayMonth } from "@/lib/format";

/** Días entre una barra y la siguiente, para saber hasta dónde llega la última. */
function stepOf(bins: readonly DateBinOut[]): number {
  const gaps = bins.slice(1).map((bin, index) => toDay(bin.date) - toDay(bins[index]?.date ?? bin.date));
  gaps.sort((a, b) => a - b);
  return Math.max(1, gaps[Math.floor(gaps.length / 2)] ?? 7);
}

/** Posición de una fecha entre otras, con decimales: 2,5 es a medio camino de la tercera a la cuarta. */
export function positionOf(date: string, dates: readonly string[]): number {
  const day = toDay(date);
  const days = dates.map(toDay);
  const last = days.length - 1;
  const step = last > 0 ? ((days[last] ?? 0) - (days[0] ?? 0)) / last : 7;
  if (day <= (days[0] ?? day)) return (day - (days[0] ?? day)) / step;
  for (let index = 0; index < last; index += 1) {
    const [from, to] = [days[index] ?? 0, days[index + 1] ?? 0];
    if (day < to) return index + (day - from) / (to - from);
  }
  return last + (day - (days[last] ?? day)) / step;
}

interface Mark {
  label: string;
  date: string;
}

/** Las fechas de fin posibles y cuánta probabilidad tiene cada tramo. */
export function finishChart(bins: readonly DateBinOut[], marks: readonly Mark[], as_of: string): ChartData {
  const step = stepOf(bins);
  const dates = bins.map((bin) => bin.date);
  const chances = bins.map((bin) => bin.probability);
  // Lo señalado tiene que caber: se añaden tramos vacíos por delante o por detrás.
  const [first, last] = [toDay(dates[0] ?? as_of), toDay(dates.at(-1) ?? as_of)];
  const wanted = marks.map((mark) => toDay(mark.date));
  for (let day = first; day > Math.min(...wanted) - 1 && dates.length < 80; ) {
    day -= step;
    dates.unshift(fromDay(day));
    chances.unshift(0);
  }
  for (let day = last; day + step < Math.max(...wanted) && dates.length < 80; ) {
    day += step;
    dates.push(fromDay(day));
    chances.push(0);
  }
  return {
    type: "bar",
    title: "Cuándo puede terminar",
    claim: "PREDICTION",
    as_of,
    is_empty: !bins.length,
    row_count: bins.length,
    source: "Simulación del plan",
    x: { kind: "time", label: "Termina en torno al" },
    y: { kind: "number", label: "Probabilidad", unit: "pct" },
    categories: dates.map((date) => ({ key: date, label: dayMonth(date), date })),
    series: [{ key: "chance", label: "Probabilidad", slot: 0, values: chances }],
    // Cada barra ocupa desde su fecha hasta la siguiente, así que su centro queda medio tramo después.
    references: marks.map((mark) => ({
      axis: "x",
      label: mark.label,
      value: positionOf(mark.date, dates) - 0.5,
    })),
  };
}

/** Probabilidad de haber terminado antes de una fecha. */
export function chanceBefore(bins: readonly DateBinOut[], date: string): number {
  const step = stepOf(bins);
  const day = toDay(date);
  let before = 0;
  for (const bin of bins) {
    const start = toDay(bin.date);
    if (day >= start + step) before = bin.cumulative;
    else if (day > start) return before + bin.probability * ((day - start) / step);
    else return before;
  }
  return before;
}

/** Dos previsiones en el mismo gráfico: cuánto adelanta o retrasa un cambio. */
export function compareChart(
  now: readonly DateBinOut[],
  then: readonly DateBinOut[],
  marks: readonly Mark[],
  as_of: string,
): ChartData {
  const all = [...now, ...then].map((bin) => toDay(bin.date));
  const step = Math.max(stepOf(now), stepOf(then));
  const low = Math.min(...all, ...marks.map((mark) => toDay(mark.date))) - step;
  const high = Math.max(...all) + 2 * step;
  const dates: string[] = [];
  for (let day = low; day <= high; day += step) dates.push(fromDay(day));
  const line = (bins: readonly DateBinOut[]) => dates.map((date) => chanceBefore(bins, date));
  return {
    type: "line",
    title: "Probabilidad de haber terminado en cada fecha",
    claim: "PREDICTION",
    as_of,
    is_empty: !all.length,
    row_count: dates.length,
    source: "Simulación del plan",
    x: { kind: "time", label: "Antes del" },
    y: { kind: "number", label: "Probabilidad", unit: "pct" },
    categories: dates.map((date) => ({ key: date, label: dayMonth(date), date })),
    series: [
      { key: "now", label: "Ahora", tone: "muted", values: line(now) },
      { key: "then", label: "Con los cambios", slot: 0, values: line(then) },
    ],
    references: marks.map((mark) => ({ axis: "x", label: mark.label, value: positionOf(mark.date, dates) })),
  };
}
