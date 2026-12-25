import { expect, test } from "vitest";
import { trimmed } from "./linked";

test("la puntuación que cierra la frase no entra en la dirección", () => {
  expect(trimmed("https://ejemplo.com/acta.")).toEqual(["https://ejemplo.com/acta", "."]);
  expect(trimmed("https://ejemplo.com/acta).")).toEqual(["https://ejemplo.com/acta", ")."]);
  expect(trimmed("https://ejemplo.com/a?x=1&y=2")).toEqual(["https://ejemplo.com/a?x=1&y=2", ""]);
});

test("un paréntesis que abre y cierra dentro de la dirección es suyo", () => {
  expect(trimmed("https://es.wikipedia.org/wiki/Diagrama_(Gantt)")).toEqual([
    "https://es.wikipedia.org/wiki/Diagrama_(Gantt)",
    "",
  ]);
});
