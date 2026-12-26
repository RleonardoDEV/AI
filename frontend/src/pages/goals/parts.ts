import type { ChartData, GoalOut, ResultOut } from "@/api/schema";
import { addDays, addMonths, daysBetween } from "@/lib/dates";
import { dayMonth, listed, NBSP, plural, quantity, shortDate } from "@/lib/format";

export interface Period {
  label: string;
  starts_on: string;
  ends_on: string;
}

const ORDINAL = ["Primer", "Segundo", "Tercer", "Cuarto"] as const;

/** Los trimestres que se suelen elegir y el año entero en el que cae el siguiente. */
export function periodsFrom(day: string): Period[] {
  const current = Number(day.slice(0, 4)) * 4 + Math.floor((Number(day.slice(5, 7)) - 1) / 3);
  const span = (from: number, count: number, label: string): Period => {
    const start = `${Math.floor(from / 4)}-${String((from % 4) * 3 + 1).padStart(2, "0")}-01`;
    return { label, starts_on: start, ends_on: addDays(addMonths(start, count * 3), -1) };
  };
  const quarters = [current, current + 1, current + 2].map((index) =>
    span(index, 1, `${ORDINAL[(index % 4) as 0 | 1 | 2 | 3]} trimestre de ${Math.floor(index / 4)}`),
  );
  const year = Math.floor((current + 1) / 4);
  return [...quarters, span(year * 4, 4, `Todo ${year}`)];
}

/** El que se propone: con menos de un mes por delante, lo normal es pensar ya en el siguiente. */
export function usualPeriod(day: string): Period {
  const [now, next] = periodsFrom(day) as [Period, Period];
  return daysBetween(day, now.ends_on) < 30 ? next : now;
}

export function scopeOf(goal: Pick<GoalOut, "is_portfolio" | "projects">): string {
  if (goal.is_portfolio) return "Toda la cartera";
  const [one, ...others] = goal.projects;
  if (!one) return "Sus proyectos ya no existen";
  if (!others.length) return one.name;
  return goal.projects.length > 3
    ? plural(goal.projects.length, "proyecto")
    : listed(goal.projects.map((project) => project.name));
}

export const spanOf = (goal: Pick<GoalOut, "starts_on" | "ends_on">): string =>
  goal.starts_on.slice(0, 4) === goal.ends_on.slice(0, 4)
    ? `${dayMonth(goal.starts_on)}${NBSP}– ${shortDate(goal.ends_on)}`
    : `${shortDate(goal.starts_on)}${NBSP}– ${shortDate(goal.ends_on)}`;

/** «objetivo 20 %», o «mínimo 90 %» si ya se cumplía y se trata de no perderlo. */
export function aimOf(result: ResultOut, currency: string): string {
  const target = quantity(result.target, result.unit, currency);
  if (!result.is_upkeep) return `objetivo ${target}`;
  return `${result.direction === "down" ? "máximo" : "mínimo"} ${target}`;
}

const WEEK = 7;

/** El avance semana a semana, con lo que tocaba hasta el final del periodo. */
export function pathOf(goal: GoalOut, today: string): ChartData {
  const days = goal.points.map((point) => point.on);
  const last = days.at(-1) ?? goal.starts_on;
  if (goal.state === "active") {
    // Un último tramo de dos días se vería como una semana entera: se une al anterior.
    for (let day = addDays(last, WEEK); daysBetween(day, goal.ends_on) > 3; day = addDays(day, WEEK)) {
      days.push(day);
    }
    days.push(goal.ends_on);
  }
  const known = new Map(goal.points.map((point) => [point.on, point]));
  // Lo que ya se cumple y solo hay que mantener cuenta entero desde el primer día, así que lo previsto
  // no es solo el tiempo pasado: sigue desde donde va hoy hasta completarse el último día.
  const reached = goal.points.at(-1)?.expected ?? 0;
  const left = Math.max(1, daysBetween(last, goal.ends_on));
  const expected = (day: string) =>
    known.get(day)?.expected ?? Math.min(100, reached + ((100 - reached) * daysBetween(last, day)) / left);
  return {
    type: "line",
    title: "Avance del objetivo",
    subtitle: "La media de sus resultados, frente a lo que tocaba en cada semana",
    as_of: today,
    is_empty: goal.points.length < 2,
    source: "Resultados del objetivo",
    row_count: goal.points.length,
    x: { kind: "time", label: "Semana", grain: "week" },
    y: { kind: "number", label: "Avance", unit: "pct" },
    categories: days.map((date) => ({ key: date, label: dayMonth(date), date })),
    series: [
      { key: "expected", label: "Previsto", slot: 0, values: days.map(expected) },
      {
        key: "progress",
        label: "Hecho",
        slot: 1,
        values: days.map((day) => known.get(day)?.progress ?? null),
      },
    ],
  };
}

export const sentenceOf = (result: ResultOut) =>
  result.text.startsWith(`${result.name}: `) ? result.text.slice(result.name.length + 2) : result.text;

/** Los valores de un resultado frente a lo que se quiere alcanzar. */
export function seriesOf(result: ResultOut, currency: string, today: string): ChartData {
  return {
    type: "line",
    title: result.name,
    // El nombre ya es el título del gráfico.
    subtitle: sentenceOf(result),
    as_of: today,
    is_empty: result.series.length < 2,
    claim: result.claim,
    currency,
    source: result.kpi ? "KPI medido cada semana" : "Valores anotados a mano",
    row_count: result.series.length,
    x: { kind: "time", label: "Semana", grain: "week" },
    y: { kind: "number", label: result.name, unit: result.unit },
    categories: result.series.map(({ on }) => ({ key: on, label: dayMonth(on), date: on })),
    series: [
      { key: "value", label: result.name, slot: 0, values: result.series.map((point) => point.value) },
    ],
    references: [
      {
        axis: "y",
        label: result.is_upkeep ? (result.direction === "down" ? "Máximo" : "Mínimo") : "Objetivo",
        value: result.target,
        is_key: true,
      },
    ],
  };
}
