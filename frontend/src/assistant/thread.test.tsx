import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { MessageOut } from "@/api/schema";
import { SessionGate } from "@/session";
import { CONFIG, ME, show } from "@/testing/app";
import { live, openTalk } from "./talk";
import { Thread } from "./thread";

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  HTMLElement.prototype.scrollTo = () => undefined;
});
afterEach(() => {
  live.set(null);
  openTalk.set(null);
});

const missing = () => Response.json({ detail: "No existe.", code: "not_found" }, { status: 404 });
const events = (list: [name: string, data: unknown][]) =>
  new Response(list.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(""));

const created_at = "2026-12-24T10:00:00Z";
const ASKED: MessageOut = { id: "q", role: "user", text: "¿Cómo vamos?", created_at };
const ANSWERED: MessageOut = {
  id: "a",
  role: "assistant",
  text: "Vamos bien.",
  created_at,
  answer: {
    engine: "local",
    statements: [{ text: "Vamos bien.", claim_type: "FACT", evidence_ids: [] }],
  },
};
const NEW = { id: "nueva", title: "¿Cómo vamos?", project_id: null, updated_at: created_at };

/** Abre el copiloto con una conversación que ya no está. */
function open({
  read = async () => {},
  ask = async () => {},
}: Partial<Record<"read" | "ask", () => Promise<void>>>) {
  const asked: unknown[] = [];
  vi.stubGlobal("fetch", async (url: string, { method, body, signal }: RequestInit) => {
    if (method === "POST") {
      const { conversation_id } = JSON.parse(String(body));
      asked.push(conversation_id);
      await ask();
      signal?.throwIfAborted();
      if (conversation_id) return missing();
      const start = { conversation_id: NEW.id, title: NEW.title, question_id: "q", message_id: "a" };
      return events([
        ["start", start],
        ["done", ANSWERED],
      ]);
    }
    if (url.endsWith("/auth/me")) return Response.json(ME);
    if (url.endsWith("/config")) return Response.json(CONFIG);
    if (url.endsWith("/conversations/nueva")) return Response.json({ ...NEW, messages: [ASKED, ANSWERED] });
    if (url.endsWith("/conversations/borrada")) await read();
    return missing();
  });
  openTalk.set("borrada");
  show(
    <SessionGate entry={null}>
      <Thread />
    </SessionGate>,
  );
  return asked;
}

test("si la conversación se borró desde otro sitio, la pregunta recién hecha empieza otra", async () => {
  // Que ya no está se sabe después de preguntar, y antes de que la pregunta tenga respuesta.
  const isAsked = Promise.withResolvers<void>();
  const asked = open({
    read: () => isAsked.promise,
    ask: () => {
      isAsked.resolve();
      return new Promise((resolve) => setTimeout(resolve, 30));
    },
  });
  const question = await screen.findByRole("textbox", { name: "Tu pregunta" });
  fireEvent.change(question, { target: { value: ASKED.text } });
  fireEvent.keyDown(question, { key: "Enter" });
  expect(await screen.findByText("Vamos bien.")).toBeTruthy();
  expect(screen.getByText(ASKED.text)).toBeTruthy();
  expect(asked).toEqual(["borrada", null]);
  expect(openTalk.get()).toBe("nueva");
});

test("si nadie ha preguntado nada, se empieza de cero", async () => {
  open({});
  await waitFor(() => expect(openTalk.get()).toBeNull());
  expect(screen.getByText(/^Pregunta por tus proyectos/)).toBeTruthy();
});
