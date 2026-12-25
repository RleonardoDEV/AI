import { describe, expect, it } from "vitest";
import type { ChartData } from "@/api/schema";
import { sheetOf, toCsv } from "./table";

const base: ChartData = { title: "Coste por fase", type: "bar", as_of: "2026-12-24", is_empty: false };

describe("los datos de un gráfico, en una hoja", () => {
  it("una fila por categoría y una columna por serie", () => {
    const data: ChartData = {
      ...base,
      x: { kind: "category", label: "Fase" },
      y: { kind: "number", label: "Coste", unit: "money" },
      categories: [
        { key: "a", label: "Análisis" },
        { key: "b", label: "Diseño" },
      ],
      series: [
        { key: "p", label: "Previsto", values: [100, 250.5] },
        { key: "r", label: "Real", values: [120, null] },
      ],
    };
    expect(sheetOf(data).columns.map((column) => column.label)).toEqual(["Fase", "Previsto", "Real"]);
    // Con marca de orden para que Excel lea bien las tildes.
    expect(toCsv(data)).toBe("\ufeffFase;Previsto;Real\r\nAnálisis;100;120\r\nDiseño;250,5;");
  });

  it("con una sola serie, la columna se llama como lo que mide", () => {
    const data: ChartData = {
      ...base,
      y: { kind: "number", label: "Coste" },
      categories: [{ key: "a", label: "Análisis" }],
      series: [{ key: "p", label: "Serie 1", values: [1] }],
    };
    expect(sheetOf(data).columns[1]?.label).toBe("Coste");
  });

  it("un texto que parece una fórmula no se ejecuta al abrirlo", () => {
    const data: ChartData = {
      ...base,
      type: "table",
      columns: [
        { key: "t", label: "Tarea", kind: "text" },
        { key: "n", label: "Días", kind: "number" },
      ],
      rows: [
        [{ value: '=HYPERLINK("http://x")' }, { value: -4 }],
        [{ value: 'Cierre; con "comillas"' }, { value: null }],
      ],
    };
    const lines = toCsv(data).slice(1).split("\r\n");
    expect(lines[1]).toBe(`"'=HYPERLINK(""http://x"")";-4`);
    expect(lines[2]).toBe('"Cierre; con ""comillas""";');
  });
});
