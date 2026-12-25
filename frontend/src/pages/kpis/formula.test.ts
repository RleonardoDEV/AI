import { expect, it } from "vitest";
import { readable } from "./formula";

const METRICS = [
  { key: "ac", label: "Coste real (AC)" },
  { key: "tasks_done", label: "Tareas terminadas" },
  { key: "tasks_open", label: "Tareas abiertas" },
];

it("lee una fórmula con los nombres de los datos", () => {
  expect(readable("ac/tasks_done", METRICS)).toBe("Coste real (AC) ÷ Tareas terminadas");
  expect(readable("max(tasks_open - tasks_done, 0) * 100", METRICS)).toBe(
    "max(Tareas abiertas − Tareas terminadas, 0) × 100",
  );
});

it("deja como está lo que no conoce", () => {
  expect(readable("ac_total + 1", METRICS)).toBe("ac_total + 1");
});
