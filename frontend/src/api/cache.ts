// La memoria de la aplicación. Se guarda también en el dispositivo para que, sin conexión,
// se pueda seguir leyendo lo último que se vio. Al cerrar sesión se borra.
import { QueryClient } from "@tanstack/react-query";
import type { PersistQueryClientOptions } from "@tanstack/react-query-persist-client";
import { del, get, set } from "idb-keyval";
import { ApiError } from "./client";

const DAY = 86_400_000;
const STORE = "atalaya-cache";

export const client = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: DAY,
      retry: (count, error) =>
        count < 2 &&
        (!(error instanceof ApiError) || error.isOffline || error.status >= 500) &&
        navigator.onLine,
    },
  },
});

/** Se guardan los datos del trabajo; nada de claves, sesiones ni borradores a medio calcular. */
const NOT_KEPT = new Set(["config", "tokens", "sessions", "search", "users", "activity", "assistant"]);

let timer: ReturnType<typeof setTimeout> | undefined;

export const persistence: Omit<PersistQueryClientOptions, "queryClient"> = {
  maxAge: 7 * DAY,
  buster: "1",
  persister: {
    // Escribir en cada cambio frenaría la aplicación: se junta lo de un par de segundos.
    persistClient: (state) => {
      clearTimeout(timer);
      timer = setTimeout(() => void set(STORE, state).catch(() => undefined), 2000);
    },
    restoreClient: () => get(STORE).catch(() => undefined),
    removeClient: () => del(STORE).catch(() => undefined),
  },
  dehydrateOptions: {
    shouldDehydrateQuery: (query) =>
      query.state.status === "success" &&
      !NOT_KEPT.has(String(query.queryKey[0])) &&
      !query.queryKey.includes("replan"),
  },
};

export async function forgetEverything(): Promise<void> {
  clearTimeout(timer);
  client.clear();
  await del(STORE).catch(() => undefined);
}
