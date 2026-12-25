import type { Category, Series } from "@/api/schema";

/** Nombre de un relleno de `app.css`. Cada uno tiene su tinta: `--on-<nombre>`. */
export type Paint = string;

export const fill = (paint: Paint) => `var(--${paint})`;
export const inkOn = (paint: Paint) => `var(--on-${paint})`;

const slot = (index: number): Paint => `s${(index % 8) + 1}`;
const tone = (name: string): Paint => (name === "info" ? "s1" : name);

export function seriesPaint(series: Series, index: number): Paint {
  return series.tone ? tone(series.tone) : slot(series.slot ?? index);
}

export function categoryPaint(category: Category | undefined, fallback: Paint): Paint {
  if (category?.tone) return tone(category.tone);
  return typeof category?.slot === "number" ? slot(category.slot) : fallback;
}

export function partPaint(category: Category, index: number): Paint {
  return categoryPaint(category, slot(index));
}

export const HEAT_STEPS = 10;

export function heatPaint(value: number, top: number): Paint {
  const last = HEAT_STEPS - 1;
  return `h${top ? Math.min(last, Math.floor((value / top) * last + 0.5)) : 0}`;
}
