import { symbol } from "./format";

/** En qué se mide una cifra. El orden es el de la lista en la que se elige. */
export const UNITS = [
  { value: "number", label: "Número" },
  { value: "count", label: "Cantidad" },
  { value: "pct", label: "Porcentaje (45 se lee 45 %)" },
  { value: "ratio", label: "Índice con decimales (0,97)" },
  { value: "currency", label: "Importe" },
  { value: "hours", label: "Horas" },
  { value: "days", label: "Días" },
  { value: "points", label: "Puntos" },
  { value: "chance", label: "Probabilidad (45 se lee 45 %)" },
] as const;

export type Unit = (typeof UNITS)[number]["value"];

/** Lo que va al final de un campo para saber qué se escribe en él. */
export function unitMark(unit: string, currency: string): string | undefined {
  if (unit === "currency") return symbol(currency);
  return { pct: "%", chance: "%", hours: "h", days: "días", points: "puntos" }[unit];
}
