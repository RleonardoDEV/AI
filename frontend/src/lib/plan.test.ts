import { describe, expect, it } from "vitest";
import { moveRange, resizeRange, workdaysIn } from "./plan";

const none = new Set<string>();
// 2026-12-11 es viernes; 2026-12-24, jueves.
const range = { start: "2026-12-11", end: "2026-12-24" };

describe("plan", () => {
  it("cuenta días laborables con los dos extremos", () => {
    expect(workdaysIn(range, none)).toBe(10);
    expect(workdaysIn(range, new Set(["2026-12-24"]))).toBe(9);
    expect(workdaysIn({ start: "2026-12-12", end: "2026-12-13" }, none)).toBe(0);
  });

  it("mueve conservando la duración y sin empezar en fin de semana", () => {
    // Un día después del viernes es sábado: pasa al lunes.
    expect(moveRange(range, 1, none)).toEqual({ start: "2026-12-14", end: "2026-12-25" });
    // Hacia atrás se apoya en el viernes anterior, no vuelve a saltar al lunes.
    expect(moveRange({ start: "2026-12-14", end: "2026-12-14" }, -1, none)).toEqual({
      start: "2026-12-11",
      end: "2026-12-11",
    });
    expect(moveRange(range, 0, none)).toBe(range);
  });

  it("salta los festivos", () => {
    const holidays = new Set(["2026-12-25"]);
    expect(moveRange(range, 3, holidays)).toEqual({ start: "2026-12-14", end: "2026-12-28" });
  });

  it("cambia un extremo sin dar la vuelta a la tarea", () => {
    expect(resizeRange(range, "end", 2, none).end).toBe("2026-12-25");
    expect(resizeRange(range, "end", -60, none).end).toBe("2026-12-11");
    expect(resizeRange(range, "start", 60, none).start).toBe("2026-12-24");
    expect(resizeRange(range, "start", 1, none).start).toBe("2026-12-14");
  });
});
