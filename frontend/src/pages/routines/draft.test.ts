import { describe, expect, it } from "vitest";
import { bodyOf, change, draftOf, EMPTY, needsProject, problemsOf, recipientsOf } from "./draft";

describe("rutina a medio escribir", () => {
  it("va y vuelve sin perder nada", () => {
    const routine = {
      trigger: { kind: "kpi", kpi: "spi", op: "below", value: 0.9 },
      action: { kind: "notify", to: "me", message: null },
    } as const;
    const body = bodyOf(draftOf(routine), null, true);
    expect(body.trigger).toEqual(routine.trigger);
    expect(body.action).toEqual(routine.action);
  });

  it("un aviso con fecha necesita mensaje; uno por una condición, no", () => {
    expect(problemsOf(EMPTY)).toHaveProperty("message");
    expect(problemsOf({ ...EMPTY, trigger: "blocked" })).toEqual({});
  });

  it("para avisar a otras personas o crear una tarea hace falta un proyecto", () => {
    expect(needsProject({ ...EMPTY, to: "team" })).toBe(true);
    expect(needsProject({ ...EMPTY, trigger: "overdue", to: "team" })).toBe(false);
    expect(needsProject({ ...EMPTY, trigger: "overdue", action: "report", to: "team" })).toBe(true);
    expect(problemsOf({ ...EMPTY, action: "task", title: "Revisar riesgos" })).toHaveProperty("project_id");
  });

  it("«cada responsable» solo vale para tareas y decisiones", () => {
    const draft = { ...EMPTY, trigger: "due" as const, to: "owner" as const };
    expect(recipientsOf(draft)).toContain("owner");
    expect(change(draft, { trigger: "health" }).to).toBe("me");
    expect(change(draft, { action: "report" }).to).toBe("me");
    expect(change(draft, { trigger: "blocked" }).to).toBe("owner");
  });

  it("los números se comprueban antes de enviarlos", () => {
    expect(problemsOf({ ...EMPTY, trigger: "due", days: "120" })).toHaveProperty("days");
    expect(problemsOf({ ...EMPTY, trigger: "due", days: "1,5" })).toHaveProperty("days");
    expect(problemsOf({ ...EMPTY, trigger: "kpi", kpi: "cpi", value: "0,95" })).toEqual({});
  });
});
