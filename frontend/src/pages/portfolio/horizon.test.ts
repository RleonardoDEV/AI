import { expect, it } from "vitest";
import type { ProjectSummaryOut } from "@/api/schema";
import { outcomeOf } from "./horizon";

const of = (values: Partial<ProjectSummaryOut>) =>
  outcomeOf(
    {
      slip_days: null,
      delay_probability: null,
      projected_finish: null,
      target_end: null,
      progress_pct: null,
      ...values,
    } as ProjectSummaryOut,
    "2026-12-24",
  ).map((text) => text?.replaceAll("\u00a0", " ") ?? null);

it("compara con lo prometido, y sin promesa dice cuándo acabaría", () => {
  expect(of({ slip_days: 8, delay_probability: 100 })[0]).toBe("8 días tarde");
  expect(of({ slip_days: -1 })).toEqual(["1 día de margen", null]);
  expect(of({ slip_days: 0 })[0]).toBe("Justo a tiempo");
  expect(of({ projected_finish: "2027-02-03", progress_pct: 40 })).toEqual([
    "Hacia el 3 feb",
    "Sin fecha comprometida",
  ]);
  expect(of({ projected_finish: "2026-12-24", progress_pct: 100 })[0]).toBe("Todo terminado");
  expect(of({ target_end: "2027-03-01", tasks_undated: 3 })).toEqual([
    "Sin previsión",
    "Faltan fechas en el plan",
  ]);
  expect(of({})[0]).toBe("Sin previsión");
});
