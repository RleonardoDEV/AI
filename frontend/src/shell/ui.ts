import { createStore } from "@/lib/store";

/** Qué partes del armazón están abiertas. El panel del copiloto se recuerda entre visitas. */
export const assistantOpen = createStore(false, "atalaya.assistant");
export const paletteOpen = createStore(false);
/** Lo que se le va a preguntar al copiloto en cuanto se abra. */
export const pendingQuestion = createStore<{ text: string; project_id?: string | undefined } | null>(null);

export function askAssistant(text: string, project_id?: string): void {
  pendingQuestion.set({ text, project_id });
  assistantOpen.set(true);
}
