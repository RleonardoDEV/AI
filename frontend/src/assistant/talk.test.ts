import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import type { AnswerOut, AskedChartIn, MessageOut } from "@/api/schema";
import { serve } from "@/testing/app";
import { ask, grown, type Live, live, turnsOf } from "./talk";

const message = (id: string, role: MessageOut["role"], text = id): MessageOut => ({
  id,
  role,
  text,
  created_at: "2026-12-24T10:00:00Z",
});
const running = (more: Partial<Live> = {}): Live => ({
  conversation_id: "c",
  question_id: "q2",
  message_id: "a2",
  question: "¿Y el coste?",
  project_id: undefined,
  answer: { engine: "local" },
  state: "running",
  error: null,
  ...more,
});
const ids = (turns: readonly MessageOut[]) => turns.map((turn) => turn.id);
const said = (text: string, ...evidence_ids: string[]) => ({
  name: "statement",
  data: {
    statement: { text, claim_type: "FACT", evidence_ids },
    evidence: evidence_ids.map((evidence_id) => ({ evidence_id, citation: evidence_id })),
  },
});

describe("la respuesta según llega", () => {
  it("junta frases, fuentes sin repetir y pasos que cambian de estado", () => {
    let answer: AnswerOut = { engine: "local" };
    for (const event of [
      { name: "step", data: { id: "s1", label: "Consultando el plan", status: "running" } },
      { name: "step", data: { id: "s1", label: "Consultando el plan", status: "done" } },
      said("Uno", "e1"),
      said("Dos", "e1", "e2"),
      { name: "follow_ups", data: ["¿Y ahora?"] },
      { name: "loquesea", data: null },
    ]) {
      answer = grown(answer, event);
    }
    expect(answer.steps).toEqual([{ id: "s1", label: "Consultando el plan", status: "done" }]);
    expect(answer.statements?.map((one) => one.text)).toEqual(["Uno", "Dos"]);
    expect(answer.evidence?.map((one) => one.evidence_id)).toEqual(["e1", "e2"]);
    expect(answer.follow_ups).toEqual(["¿Y ahora?"]);
  });

  it("retira lo que no se sostiene y sigue con lo nuevo", () => {
    let answer = grown({ engine: "local" }, said("Mal"));
    answer = grown(answer, { name: "reset", data: null });
    answer = grown(answer, said("Bien"));
    expect(answer.statements?.map((one) => one.text)).toEqual(["Bien"]);
  });
});

describe("los turnos de la conversación", () => {
  const saved = [message("q1", "user"), message("a1", "assistant")];

  it("añade la pregunta y la respuesta que están llegando", () => {
    expect(ids(turnsOf(saved, running()))).toEqual(["q1", "a1", "q2", "a2"]);
  });

  it("no repite lo que el servidor ya ha guardado", () => {
    const all = [...saved, message("q2", "user"), message("a2", "assistant")];
    expect(ids(turnsOf(all.slice(0, 3), running()))).toEqual(["q1", "a1", "q2", "a2"]);
    expect(ids(turnsOf(all, running({ state: "stopped" })))).toEqual(["q1", "a1", "q2", "a2"]);
  });

  it("una pregunta repetida tras un fallo sale una vez", () => {
    const failed = [...saved, message("q2", "user", "¿Y el coste?")];
    const again = running({ question_id: "q3", message_id: "a3" });
    expect(ids(turnsOf(failed, again))).toEqual(["q1", "a1", "q3", "a3"]);
  });
});

describe("preguntar", () => {
  it("si falla, guarda la pregunta entera para reintentarla: proyecto y gráfico", async () => {
    const calls = serve({ "POST /assistant/ask": [503, { detail: "Ahora no.", code: "unavailable" }] });
    const chart: AskedChartIn = { spec: { type: "bar", dataset: "tasks" }, project_ids: ["p"] };
    await ask(new QueryClient(), "Explícame el gráfico «Horas».", "p", chart);
    expect(calls[0]?.body).toMatchObject({
      question: "Explícame el gráfico «Horas».",
      project_id: "p",
      chart,
    });
    expect(live.get()).toMatchObject({ state: "failed", project_id: "p", chart });
  });
});
