import { describe, expect, it } from "vitest";
import type { ScheduledTaskOut, TaskOut } from "@/api/schema";
import { type Item, rangeOf, spanOf } from "./model";

function item(task: Partial<TaskOut>, plan?: Partial<ScheduledTaskOut>): Item {
  return {
    task: { status: "NOT_STARTED", planned_start: null, planned_end: null, actual_start: null, ...task },
    plan: plan && { start: "2026-12-28", finish: "2027-01-04", supposed: false, ...plan },
    isOpen: true,
    slip: 0,
  } as Item;
}

describe("lo que ocupa una tarea en el cronograma", () => {
  it("son sus fechas, o las reales si ya está hecha", () => {
    const dates = { planned_start: "2026-12-01", planned_end: "2026-12-10" };
    expect(rangeOf(item(dates))).toEqual({ start: "2026-12-01", end: "2026-12-10" });
    expect(rangeOf(item({ ...dates, status: "DONE", actual_end: "2026-12-14" }))).toEqual({
      start: "2026-12-14",
      end: "2026-12-14",
    });
    expect(rangeOf(item({ planned_end: "2026-12-10" }))).toEqual({ start: "2026-12-10", end: "2026-12-10" });
  });

  it("sin fechas, se deduce de lo que va delante o no se dibuja", () => {
    expect(rangeOf(item({}, {}))).toEqual({ start: "2026-12-28", end: "2027-01-04" });
    expect(rangeOf(item({}, { supposed: true }))).toBeNull();
    expect(rangeOf(item({ status: "DONE" }, { supposed: true }))).toBeNull();
    expect(rangeOf(item({}))).toBeNull();
    expect(spanOf([item({}, { supposed: true })])).toBeNull();
  });
});
