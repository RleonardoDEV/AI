// La conversación con el copiloto. La respuesta en marcha vive fuera de las pantallas: se
// puede seguir navegando mientras llega, y el panel y la pantalla completa enseñan la misma.
import type { QueryClient } from "@tanstack/react-query";
import { ApiError, errorText, send } from "@/api/client";
import { q } from "@/api/queries";
import type {
  AnswerOut,
  AskedChartIn,
  ChartItemOut,
  CitationOut,
  ConversationDetailOut,
  MessageOut,
  Proposal,
  Statement,
  StepOut,
} from "@/api/schema";
import { readEvents, type ServerEvent } from "@/api/stream";
import { createStore } from "@/lib/store";

/** La conversación abierta. Se recuerda entre visitas. */
export const openTalk = createStore<string | null>(null, "atalaya.talk");

export interface Live {
  conversation_id: string | null;
  question_id: string;
  message_id: string;
  question: string;
  project_id: string | undefined;
  chart?: AskedChartIn | undefined;
  answer: AnswerOut;
  state: "running" | "stopped" | "failed";
  error: string | null;
}

export const live = createStore<Live | null>(null);

const EMPTY: AnswerOut = { engine: "local" };

function put<T>(list: readonly T[] | undefined, item: T, keyOf: (item: T) => string): T[] {
  const old = list ?? [];
  const at = old.findIndex((one) => keyOf(one) === keyOf(item));
  return at < 0 ? [...old, item] : old.map((one, index) => (index === at ? item : one));
}

/** La respuesta con un suceso más. */
export function grown(answer: AnswerOut, { name, data }: ServerEvent): AnswerOut {
  switch (name) {
    case "step":
      return { ...answer, steps: put(answer.steps, data as StepOut, (step) => step.id) };
    case "statement": {
      const { statement, evidence } = data as { statement: Statement; evidence: CitationOut[] };
      return {
        ...answer,
        statements: [...(answer.statements ?? []), statement],
        evidence: evidence.reduce(
          (all, one) => put(all, one, (item) => item.evidence_id),
          [...(answer.evidence ?? [])],
        ),
      };
    }
    case "chart":
      return { ...answer, charts: put(answer.charts, data as ChartItemOut, (chart) => chart.id) };
    case "proposal":
      return { ...answer, proposals: put(answer.proposals, data as Proposal, (one) => one.id) };
    case "note":
      return { ...answer, note: (data as { text: string }).text };
    case "notice":
      return { ...answer, notice: (data as { text: string }).text };
    case "follow_ups":
      return { ...answer, follow_ups: data as string[] };
    case "reset":
      // Lo que se había enseñado no se sostiene con los datos: se retira.
      return { ...answer, statements: [], discarded: 0 };
    default:
      return answer;
  }
}

/** Los mensajes guardados más lo que está llegando, sin repetir lo que ya está en los dos. */
export function turnsOf(saved: readonly MessageOut[], now: Live | null): MessageOut[] {
  const turns = [...saved];
  const has = (id: string) => turns.some((message) => message.id === id);
  if (now) {
    const created_at = new Date().toISOString();
    if (!has(now.question_id)) {
      turns.push({ id: now.question_id, role: "user", text: now.question, created_at });
    }
    if (!has(now.message_id)) {
      turns.push({ id: now.message_id, role: "assistant", text: "", created_at, answer: now.answer });
    }
  }
  // Una pregunta que falló y se volvió a hacer cuenta una vez.
  return turns.filter((message, index) => {
    const next = turns[index + 1];
    return !(message.role === "user" && next?.role === "user" && next.text === message.text);
  });
}

// ── Preguntar ────────────────────────────────────────────────────────────

let running: AbortController | null = null;

interface Start {
  conversation_id: string;
  title: string;
  question_id: string;
  message_id: string;
}

const keyOf = (id: string) => q.conversation(id).queryKey;

type Talk = ConversationDetailOut;

/**
 * Apunta en una conversación algo que el servidor ya tiene guardado. Una lectura que empezó antes no
 * lo trae, y al llegar lo borraría de la pantalla: se descarta y se vuelve a pedir.
 */
export async function amend(
  client: QueryClient,
  id: string,
  change: (old: Talk | undefined) => Talk | undefined,
): Promise<void> {
  const queryKey = keyOf(id);
  const isPartial = client.isFetching({ queryKey }) > 0 || !client.getQueryData(queryKey);
  await client.cancelQueries({ queryKey });
  client.setQueryData<Talk>(queryKey, change);
  if (isPartial) void client.invalidateQueries({ queryKey });
}

/** Añade un mensaje. Si la conversación no se ha leído todavía, lo de antes llega después. */
function append(client: QueryClient, talk: Talk, message: MessageOut): Promise<void> {
  return amend(client, talk.id, (old = talk) =>
    old.messages.some((one) => one.id === message.id)
      ? old
      : { ...old, updated_at: message.created_at, messages: [...old.messages, message] },
  );
}

export async function ask(
  client: QueryClient,
  question: string,
  project_id?: string,
  chart?: AskedChartIn,
): Promise<void> {
  stop(client);
  const control = new AbortController();
  running = control;
  let now: Live = {
    conversation_id: openTalk.get(),
    question_id: "question",
    message_id: "answer",
    question,
    project_id,
    chart,
    answer: EMPTY,
    state: "running",
    error: null,
  };
  const show = (next: Partial<Live>) => {
    if (running !== control) return;
    now = { ...now, ...next };
    live.set(now);
  };
  show({});

  const open = () =>
    send("post", "/assistant/ask", {
      body: {
        question,
        conversation_id: now.conversation_id,
        project_id: project_id ?? null,
        chart: chart ?? null,
      },
      signal: control.signal,
    });
  try {
    const response = await open().catch((error: unknown) => {
      // La conversación se borró desde otro sitio: la pregunta empieza una nueva.
      if (!(error instanceof ApiError && error.status === 404 && now.conversation_id)) throw error;
      openTalk.set(null);
      show({ conversation_id: null });
      return open();
    });
    let talk: Talk | undefined;
    for await (const event of readEvents(response)) {
      if (event.name === "start") {
        const { conversation_id: id, title, question_id, message_id } = event.data as Start;
        const created_at = new Date().toISOString();
        talk = { id, title, project_id: project_id ?? null, updated_at: created_at, messages: [] };
        if (!now.conversation_id) {
          // Recién creada: no hay nada más que leer.
          client.setQueryData<Talk>(keyOf(id), talk);
          if (openTalk.get() === null) openTalk.set(id);
          void client.invalidateQueries({ queryKey: q.conversations().queryKey });
        }
        show({ conversation_id: id, question_id, message_id });
        await append(client, talk, { id: question_id, role: "user", text: question, created_at });
      } else if (event.name === "done") {
        if (talk) await append(client, talk, event.data as MessageOut);
        if (running === control) live.set(null);
        void client.invalidateQueries({ queryKey: q.conversations().queryKey });
        return;
      } else if (event.name === "error") {
        return show({ state: "failed", error: (event.data as { text: string }).text });
      } else {
        show({ answer: grown(now.answer, event) });
      }
    }
    if (!control.signal.aborted) show({ state: "failed", error: "Se ha cortado la conexión." });
  } catch (error) {
    if (!control.signal.aborted) show({ state: "failed", error: errorText(error) });
  } finally {
    if (running === control) running = null;
  }
}

/** Deja de escuchar. El servidor guarda lo que ya se había leído. */
export function stop(client: QueryClient): void {
  if (!running) return;
  running.abort();
  running = null;
  const now = live.get();
  if (!now) return;
  live.set({ ...now, state: "stopped" });
  const id = now.conversation_id;
  if (id) setTimeout(() => void client.invalidateQueries({ queryKey: keyOf(id) }), 900);
}

/** Abre otra conversación, o ninguna para empezar de cero. */
export function openConversation(client: QueryClient, id: string | null): void {
  stop(client);
  live.set(null);
  openTalk.set(id);
}
