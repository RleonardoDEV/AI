import type { AskedChartIn } from "@/api/schema";
import { createStore } from "@/lib/store";

/** Qué partes del armazón están abiertas. El panel del copiloto se recuerda entre visitas. */
export const assistantOpen = createStore(false, "atalaya.assistant");
export const paletteOpen = createStore(false);
interface Question {
  text: string;
  /** `null` es toda la cartera. Sin valor, lo que haya elegido quien habla con el copiloto. */
  project_id?: string | null | undefined;
  /** El gráfico que se tiene delante, si se pregunta por uno. */
  chart?: AskedChartIn | undefined;
}

/** Lo que se le va a preguntar al copiloto en cuanto se abra. */
export const pendingQuestion = createStore<Question | null>(null);

export function askAssistant(text: string, project_id?: string | null, chart?: AskedChartIn): void {
  pendingQuestion.set({ text, project_id, chart });
  assistantOpen.set(true);
}

let wantsFocus = false;

/** Abre o cierra el panel. Si lo abre una persona, el cursor va al cuadro para preguntar. */
export function toggleAssistant(): void {
  wantsFocus = !assistantOpen.get();
  assistantOpen.set(!assistantOpen.get());
}

/** Al recargar la página con el panel abierto no hay que quitarle el foco a nadie. */
export function takeAssistantFocus(): boolean {
  const had = wantsFocus;
  wantsFocus = false;
  return had;
}
