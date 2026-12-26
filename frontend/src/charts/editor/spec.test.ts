import { describe, expect, it } from "vitest";
import type { DatasetOut, FieldOut } from "@/api/schema";
import {
  COUNT,
  filterOn,
  isPossible,
  measureKey,
  measureOf,
  nextMeasure,
  ready,
  startWith,
  withType,
} from "./spec";

const field = (key: string, kind: string, unit = "count"): FieldOut => ({
  key,
  label: key,
  kind,
  unit,
  options: [],
  claim: "FACT",
  is_metric: false,
});
const tasks: DatasetOut = {
  key: "tasks",
  label: "Tareas",
  noun: "tareas",
  description: "",
  title_field: "title",
  default_date: "planned_end",
  has_metrics: false,
  fields: [
    field("title", "text"),
    field("owner", "text"),
    field("status", "enum"),
    field("planned_end", "date"),
    field("hours", "number", "hours"),
    field("progress", "number", "pct"),
  ],
};
const projects: DatasetOut = {
  ...tasks,
  key: "projects",
  has_metrics: true,
  title_field: "project",
  default_date: null,
  fields: [
    field("health", "enum"),
    field("project", "text"),
    { ...field("cycle_days", "number", "days"), is_metric: true },
    { ...field("tasks_open", "number"), is_metric: true },
    { ...field("spend", "number", "currency"), is_metric: true },
  ],
};
const kpis = [
  { key: "spi", name: "Plazo", category: "Plazo", unit: "ratio" },
  { key: "cpi", name: "Coste", category: "Coste", unit: "ratio" },
  { key: "progress", name: "Avance", category: "Plazo", unit: "pct" },
];

describe("definición de un gráfico", () => {
  it("empieza por algo que se puede contar", () => {
    expect(startWith(tasks)).toMatchObject({ type: "hbar", x: { field: "status" }, measures: [COUNT] });
    expect(startWith(projects)).toMatchObject({ x: { field: "project" }, measures: [{ kpi: "spi" }] });
  });

  it("al cambiar de tipo conserva lo que sigue valiendo", () => {
    const start = { ...startWith(tasks), x: { field: "owner" }, series: { field: "status" } };
    const columns = withType(start, "bar", tasks, kpis);
    expect(columns.x).toEqual({ field: "owner" });
    expect(columns.series).toEqual({ field: "status" });
    const line = withType(columns, "line", tasks, kpis);
    expect(line.x).toEqual({ field: "planned_end" });
    expect(line.series).toEqual({ field: "status" });
  });

  it("pide lo que cada tipo necesita", () => {
    const start = startWith(tasks);
    expect(withType(start, "heatmap", tasks, kpis).series).toBeTruthy();
    expect(withType(start, "heatmap", tasks, kpis).series?.field).not.toBe("status");
    expect(withType(start, "scatter", tasks, kpis).measures).toHaveLength(2);
    expect(withType(start, "stat", tasks, kpis)).toMatchObject({ x: null, series: null, measures: [COUNT] });
    const list = withType(start, "list", tasks, kpis);
    expect(list.columns).toEqual(["title", "owner", "status", "planned_end"]);
    expect(list.order_by).toBe("planned_end");
  });

  it("con desglose solo cabe una medida", () => {
    const two = { ...startWith(tasks), measures: [COUNT, { field: "hours" }], series: { field: "owner" } };
    expect(withType(two, "bar", tasks, kpis).measures).toEqual([COUNT]);
  });

  it("en un mismo eje solo deja medidas de la misma unidad", () => {
    const table = {
      ...startWith(projects),
      type: "table" as const,
      measures: [{ kpi: "progress" }, { kpi: "spi" }, { kpi: "cpi" }],
    };
    expect(withType(table, "bar", projects, kpis).measures).toEqual([{ kpi: "progress" }]);
    const speed = { ...table, measures: [{ kpi: "spi" }, { kpi: "progress" }, { kpi: "cpi" }] };
    expect(withType(speed, "bar", projects, kpis).measures).toEqual([{ kpi: "spi" }, { kpi: "cpi" }]);
    // Y la que se ofrece para añadir también va con las que hay.
    const bars = withType(table, "bar", projects, kpis);
    expect(nextMeasure({ ...bars, measures: [{ kpi: "spi" }] }, projects, kpis)).toEqual({ kpi: "cpi" });
    expect(nextMeasure(bars, projects, kpis)).toBeNull();
    expect(nextMeasure({ ...table, measures: [{ kpi: "spi" }] }, projects, kpis)).toEqual({ kpi: "cpi" });
  });

  it("reparte solo lo que se puede sumar", () => {
    const share = withType(startWith(projects), "share", projects, kpis);
    expect(share.x).toEqual({ field: "project" });
    expect(share.measures).toEqual([{ field: "tasks_open", agg: "sum" }]);
    const spend = { ...startWith(projects), measures: [{ field: "spend" }] };
    expect(withType(spend, "share", projects, kpis).measures).toEqual([{ field: "spend", agg: "sum" }]);
    const mean = { ...startWith(tasks), measures: [{ field: "hours", agg: "mean" as const }] };
    expect(withType(mean, "share", tasks, kpis).measures).toEqual([COUNT]);
    // Repartir un total entre fechas no dice nada: se busca otra cosa por la que agrupar.
    const monthly = { ...startWith(tasks), x: { field: "planned_end" } };
    expect(withType(monthly, "share", tasks, kpis).x).toEqual({ field: "status" });
  });

  it("sin fechas no ofrece líneas ni áreas", () => {
    expect(isPossible("line", tasks)).toBe(true);
    expect(isPossible("line", projects)).toBe(false);
    expect(isPossible("area", projects)).toBe(false);
    expect(isPossible("bar", projects)).toBe(true);
  });

  it("escribe y lee cada medida", () => {
    for (const measure of [COUNT, { field: "hours" }, { kpi: "spi" }]) {
      expect(measureOf(measureKey(measure))).toEqual(measure);
    }
    expect(measureOf("field:hours", "mean")).toEqual({ field: "hours", agg: "mean" });
  });

  it("no manda filtros a medio escribir", () => {
    const [status, date] = [tasks.fields[2] as FieldOut, tasks.fields[3] as FieldOut];
    const spec = {
      ...startWith(tasks),
      filters: [filterOn(status), filterOn(date), filterOn(date, "empty")],
    };
    expect(ready(spec).filters).toEqual([
      { field: "planned_end", op: "last_days", values: [30] },
      { field: "planned_end", op: "empty", values: [] },
    ]);
  });
});
