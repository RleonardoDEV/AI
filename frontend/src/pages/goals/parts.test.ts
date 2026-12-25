import { describe, expect, it } from "vitest";
import type { GoalOut } from "@/api/schema";
import { pathOf, periodsFrom, usualPeriod } from "./parts";

describe("periodos", () => {
  it("ofrece tres trimestres y el año del siguiente", () => {
    expect(periodsFrom("2026-08-14")).toEqual([
      { label: "Tercer trimestre de 2026", starts_on: "2026-07-01", ends_on: "2026-09-30" },
      { label: "Cuarto trimestre de 2026", starts_on: "2026-10-01", ends_on: "2026-12-31" },
      { label: "Primer trimestre de 2027", starts_on: "2027-01-01", ends_on: "2027-03-31" },
      { label: "Todo 2026", starts_on: "2026-01-01", ends_on: "2026-12-31" },
    ]);
  });

  it("a final de trimestre propone el siguiente", () => {
    expect(usualPeriod("2026-12-25").label).toBe("Primer trimestre de 2027");
    expect(usualPeriod("2026-10-05").label).toBe("Cuarto trimestre de 2026");
  });
});

describe("gráfico del avance", () => {
  const goal = {
    starts_on: "2026-12-01",
    ends_on: "2026-12-31",
    state: "active",
    points: [
      { on: "2026-12-01", progress: 0, expected: 0 },
      { on: "2026-12-08", progress: 30, expected: 23.3 },
    ],
  } as unknown as GoalOut;

  it("sigue lo previsto hasta el final y no inventa avance", () => {
    const data = pathOf(goal, "2026-12-10");
    expect(data.categories?.map((day) => day.key)).toEqual([
      "2026-12-01",
      "2026-12-08",
      "2026-12-15",
      "2026-12-22",
      "2026-12-31",
    ]);
    const [expected, done] = data.series ?? [];
    expect(expected?.values.at(-1)).toBe(100);
    expect(done?.values).toEqual([0, 30, null, null, null]);
  });

  it("uno terminado acaba donde acabó", () => {
    const data = pathOf({ ...goal, state: "ended" }, "2027-01-20");
    expect(data.categories).toHaveLength(2);
  });
});
