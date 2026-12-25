import { describe, expect, it } from "vitest";
import type { DatasetOut, FieldOut } from "@/api/schema";
import { COUNT, filterOn, measureKey, measureOf, ready, startWith, withType } from "./spec";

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
  fields: [field("health", "enum"), field("project", "text"), field("spi", "number", "ratio")],
};

describe("definición de un gráfico", () => {
  it("empieza por algo que se puede contar", () => {
    expect(startWith(tasks)).toMatchObject({ type: "hbar", x: { field: "status" }, measures: [COUNT] });
    expect(startWith(projects)).toMatchObject({ x: { field: "project" }, measures: [{ kpi: "spi" }] });
  });

  it("al cambiar de tipo conserva lo que sigue valiendo", () => {
    const start = { ...startWith(tasks), x: { field: "owner" }, series: { field: "status" } };
    const columns = withType(start, "bar", tasks);
    expect(columns.x).toEqual({ field: "owner" });
    expect(columns.series).toEqual({ field: "status" });
    const line = withType(columns, "line", tasks);
    expect(line.x).toEqual({ field: "planned_end" });
    expect(line.series).toEqual({ field: "status" });
  });

  it("pide lo que cada tipo necesita", () => {
    const start = startWith(tasks);
    expect(withType(start, "heatmap", tasks).series).toBeTruthy();
    expect(withType(start, "heatmap", tasks).series?.field).not.toBe("status");
    expect(withType(start, "scatter", tasks).measures).toHaveLength(2);
    expect(withType(start, "stat", tasks)).toMatchObject({ x: null, series: null, measures: [COUNT] });
    const list = withType(start, "list", tasks);
    expect(list.columns).toEqual(["title", "owner", "status", "planned_end"]);
    expect(list.order_by).toBe("planned_end");
  });

  it("con desglose solo cabe una medida", () => {
    const two = { ...startWith(tasks), measures: [COUNT, { field: "hours" }], series: { field: "owner" } };
    expect(withType(two, "bar", tasks).measures).toEqual([COUNT]);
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
