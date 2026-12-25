import { describe, expect, it } from "vitest";
import { highlight } from "./highlight";

const hits = (text: string, query: string) =>
  highlight(text, query)
    .filter((piece) => piece.isHit)
    .map((piece) => piece.text);

describe("palabras señaladas", () => {
  it("no mira tildes ni mayúsculas", () => {
    expect(hits("La Migración empieza el lunes", "migracion")).toEqual(["Migración"]);
  });

  it("encuentra el singular del plural y al revés", () => {
    expect(hits("Una incidencia y dos incidencias", "incidencias")).toEqual(["incidencia", "incidencias"]);
    expect(hits("Los proveedores", "proveedor")).toEqual(["proveedores"]);
  });

  it("no señala las palabras de relleno", () => {
    expect(hits("El coste de la licencia", "coste de la licencia")).toEqual(["coste", "licencia"]);
    expect(highlight("Nada", "de la")).toEqual([{ text: "Nada", isHit: false }]);
  });

  it("conserva el texto entero", () => {
    const text = "Plazo: 15 de enero, a más tardar.";
    expect(
      highlight(text, "enero plazo")
        .map((piece) => piece.text)
        .join(""),
    ).toBe(text);
  });
});
