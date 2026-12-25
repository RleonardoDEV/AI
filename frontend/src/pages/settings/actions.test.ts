import { describe, expect, it } from "vitest";
import type { ActivityOut } from "@/api/schema";
import { sayWhat, whereOf } from "./actions";

const nameOf = (id: unknown) => (id === "u1" ? "Leo Marín" : null);
const say = (action: string, detail: ActivityOut["detail"] = {}) =>
  sayWhat({ action, detail }, nameOf).replaceAll("\u00a0", " ");

describe("actividad en palabras", () => {
  it.each([
    ["task.created", { key: "T-2" }, "ha creado la tarea T-2"],
    ["task.created", { key: "T-2", routine_id: "x" }, "ha creado la tarea T-2 con una rutina"],
    [
      "task.updated",
      { key: "F3", fields: ["status", "progress_pct"] },
      "ha cambiado la tarea F3: estado y avance",
    ],
    ["task.updated", { count: 4 }, "ha cambiado 4 tareas a la vez"],
    ["account.linked", {}, "ha unido su cuenta de Microsoft"],
    ["user.joined", { role: "MEMBER" }, "ha entrado por primera vez, con un rol dado en Entra ID"],
    ["user.updated", { target: "u1", fields: ["role"] }, "ha cambiado la cuenta de Leo Marín: rol"],
    ["project.shared", { target: "otro" }, "ha compartido el proyecto con una persona"],
    ["plan.replanned", { moved: 6 }, "ha aplicado un reajuste que mueve 6 tareas"],
    [
      "minutes.applied",
      { created: ["T-1", "R-2"], updated: ["T-3"] },
      "ha aplicado un acta: 2 altas y 1 cambio",
    ],
    ["report.exported", { format: "pptx" }, "ha descargado un informe en PowerPoint"],
    [
      "report.shared",
      { days: 30, has_code: true },
      "ha creado un enlace público a un informe, para 30 días y con código",
    ],
    ["goal.measured", { results: 1 }, "ha anotado 1 valor de un objetivo"],
    ["comment.added", { key: "R-6", target: "risk" }, "ha comentado en R-6"],
    [
      "workspace.updated",
      { fields: ["currency", "holidays"] },
      "ha cambiado los ajustes del espacio: moneda y festivos",
    ],
  ])("%s", (action, detail, text) => {
    expect(say(action, detail)).toBe(text);
  });

  it("un campo que no se conoce no aparece con su nombre interno", () => {
    expect(say("task.updated", { key: "F3", fields: ["row_version"] })).toBe("ha cambiado la tarea F3");
  });

  it("una acción que no se conoce se dice igual", () => {
    expect(say("cosa.nueva")).toBe("ha hecho un cambio (cosa.nueva)");
  });

  it("lleva a la ficha de lo que cambió, salvo si se ha borrado", () => {
    const entry = { id: "1", at: "", user: "", project: "ERP", project_id: "p" };
    expect(whereOf({ ...entry, action: "task.updated", detail: { key: "F3" } })).toBe(
      "/projects/p/plan?item=F3",
    );
    expect(whereOf({ ...entry, action: "risk.created", detail: { key: "R-6" } })).toBe(
      "/projects/p/register?item=R-6",
    );
    expect(whereOf({ ...entry, action: "comment.added", detail: { key: "I-2", target: "register" } })).toBe(
      "/projects/p/register?item=I-2",
    );
    expect(whereOf({ ...entry, action: "task.deleted", detail: { key: "F3" } })).toBe("/projects/p");
    expect(whereOf({ ...entry, project_id: null, action: "session.opened", detail: {} })).toBeNull();
  });
});
