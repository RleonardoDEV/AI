import { describe, expect, it } from "vitest";
import { between, spread, valueScale } from "./scale";

// Los mismos casos que `backend/tests/test_reports.py`: la pantalla y el informe dibujan igual.
describe("las marcas de un eje", () => {
  it.each([
    [[0, 10], "count", [0, 5, 10]],
    [[0, 1], "hours", [0, 1]],
    [[0, 0.1], "chance", [0, 1]],
    [[0, 1], "pct", [0, 0.5, 1]],
    [[0.97, 1.05], "ratio", [0.96, 0.98, 1, 1.02, 1.04, 1.06]],
    [[20_000, 29_000], "currency", [20_000, 25_000, 30_000]],
    [[0, 1_000_000], "currency", [0, 250_000, 500_000, 750_000, 1_000_000]],
    [[1_000_000, 1_900_000], "currency", [1_000_000, 1_500_000, 2_000_000]],
  ])("se pueden escribir tal cual: %j en %s", (values, unit, ticks) => {
    expect(valueScale(values, 0, 100, { unit }).ticks).toEqual(ticks);
  });
});

describe("el eje horizontal", () => {
  const at = (...days: (string | null)[]) =>
    spread(
      days.map((date, index) => ({ key: String(index), label: "", date })),
      0,
      100,
    );

  it("coloca las fechas según los días que hay entre ellas", () => {
    expect(at("2026-12-01", "2026-12-06", "2026-12-11", "2026-12-21")).toEqual([0, 25, 50, 100]);
  });

  it("va a pasos iguales si no hay fechas o falta alguna", () => {
    expect(at(null, null, null)).toEqual([0, 50, 100]);
    expect(at("2026-12-01", null, "2026-12-21")).toEqual([0, 50, 100]);
    expect(at("2026-12-01")).toEqual([50]);
  });

  it("sabe dónde cae lo que está entre dos puntos", () => {
    const place = between([0, 25, 50, 100]);
    expect([place(0), place(1.5), place(2.5), place(3)]).toEqual([0, 37.5, 75, 100]);
    expect(between([50])(0)).toBe(50);
  });
});
