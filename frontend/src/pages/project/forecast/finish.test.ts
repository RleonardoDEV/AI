import { describe, expect, it } from "vitest";
import { chanceBefore, compareChart, finishChart, positionOf } from "./finish";

const bins = [
  { date: "2027-01-04", probability: 20, cumulative: 20 },
  { date: "2027-01-11", probability: 50, cumulative: 70 },
  { date: "2027-01-18", probability: 30, cumulative: 100 },
];

describe("previsión de fin", () => {
  it("sitúa una fecha entre otras", () => {
    const dates = bins.map((bin) => bin.date);
    expect(positionOf("2027-01-04", dates)).toBe(0);
    expect(positionOf("2027-01-18", dates)).toBe(2);
    expect(positionOf("2027-01-08", dates)).toBeCloseTo(4 / 7);
    expect(positionOf("2027-01-25", dates)).toBe(3);
    expect(positionOf("2026-12-28", dates)).toBe(-1);
  });

  it("acumula la probabilidad de haber terminado", () => {
    expect(chanceBefore(bins, "2027-01-04")).toBe(0);
    expect(chanceBefore(bins, "2027-01-11")).toBe(20);
    expect(chanceBefore(bins, "2027-01-18")).toBe(70);
    expect(chanceBefore(bins, "2027-01-25")).toBe(100);
    expect(chanceBefore(bins, "2027-06-01")).toBe(100);
  });

  it("hace sitio a la fecha comprometida aunque quede fuera de lo simulado", () => {
    const chart = finishChart(bins, [{ label: "Comprometida", date: "2026-12-20" }], "2026-12-01");
    const first = chart.categories?.[0]?.date ?? "";
    expect(first <= "2026-12-20").toBe(true);
    const at = chart.references?.[0]?.value ?? -9;
    expect(at).toBeGreaterThanOrEqual(-0.5);
    expect(chart.series?.[0]?.values.reduce((sum: number, value) => sum + (value ?? 0), 0)).toBe(100);
  });

  it("compara dos previsiones con las mismas fechas", () => {
    const later = bins.map((bin) => ({ ...bin, date: bin.date.replace("2027-01", "2027-02") }));
    const chart = compareChart(bins, later, [{ label: "Comprometida", date: "2027-01-10" }], "2026-12-01");
    const [now, then] = chart.series ?? [];
    expect(now?.values[0]).toBe(0);
    expect(now?.values.at(-1)).toBe(100);
    expect(then?.values.at(-1)).toBe(100);
    now?.values.forEach((value, index) => {
      expect(value ?? 0).toBeGreaterThanOrEqual(then?.values[index] ?? 0);
    });
  });
});
