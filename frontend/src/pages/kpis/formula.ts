import type { MetricOut } from "@/api/schema";

const SIGNS: Record<string, string> = { "*": "×", "/": "÷", "-": "−" };

/** La fórmula leída en voz alta: «ac / tasks_done» es «Coste real (AC) ÷ Tareas terminadas». */
export function readable(formula: string, metrics: readonly Pick<MetricOut, "key" | "label">[]): string {
  const names = new Map(metrics.map((metric) => [metric.key, metric.label]));
  return formula
    .replace(/[a-z_][a-z0-9_]*|[*/-]/gi, (piece) => names.get(piece) ?? SIGNS[piece] ?? piece)
    .replace(/\s*([×÷−+])\s*/g, " $1 ")
    .replace(/\s+/g, " ")
    .trim();
}
