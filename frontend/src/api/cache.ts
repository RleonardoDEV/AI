// La memoria de la aplicación. Se guarda también en el dispositivo para que, sin conexión,
// se pueda seguir leyendo lo último que se vio. Al cerrar sesión se borra.
import { QueryClient } from "@tanstack/react-query";
import type { PersistedClient, PersistQueryClientOptions } from "@tanstack/react-query-persist-client";
import { del, get, set } from "idb-keyval";
import { ApiError, isReachable } from "./client";

const DAY = 86_400_000;
const STORE = "atalaya-cache";

export const client = new QueryClient({
  defaultOptions: {
    // Sin conexión se intenta igual y se dice al momento: dejarlo en espera haría creer que
    // un cambio se ha guardado.
    mutations: { networkMode: "always" },
    queries: {
      networkMode: "always",
      refetchOnReconnect: true,
      staleTime: 30_000,
      gcTime: DAY,
      retry: (count, error) =>
        count < 2 &&
        (!(error instanceof ApiError) || error.isOffline || error.status >= 500) &&
        navigator.onLine,
    },
  },
});

// Al recuperar la conexión se vuelve a pedir todo lo que está a la vista, también lo que falló.
isReachable.subscribe(() => {
  if (isReachable.get()) void client.invalidateQueries();
});

/**
 * Se guardan los datos del trabajo; nada de claves, sesiones ni borradores a medio calcular.
 * Tampoco que nadie ha entrado: puede dejar de ser verdad en otra pestaña o al volver de
 * identificarse en Microsoft.
 */
const NOT_KEPT = new Set(["config", "tokens", "sessions", "search", "users", "activity", "assistant"]);

let timer: ReturnType<typeof setTimeout> | undefined;
let latest: PersistedClient | undefined;

function save() {
  clearTimeout(timer);
  timer = undefined;
  if (latest) void set(STORE, latest).catch(() => undefined);
  latest = undefined;
}

function discard(): Promise<void> {
  clearTimeout(timer);
  timer = undefined;
  latest = undefined;
  return del(STORE).catch(() => undefined);
}

// En el teléfono, dejar la aplicación suele ser lo último que se sabe de ella.
globalThis.document?.addEventListener("visibilitychange", () => {
  if (document.hidden) save();
});

export const persistence: Omit<PersistQueryClientOptions, "queryClient"> = {
  maxAge: 7 * DAY,
  buster: "1",
  persister: {
    // Escribir en cada cambio frenaría la aplicación: se junta lo de un par de segundos. El
    // plazo cuenta desde el primero: si empezara de nuevo con cada uno, podría no llegar nunca.
    persistClient: (state) => {
      latest = state;
      timer ??= setTimeout(save, 2000);
    },
    // Lo guardado se enseña al momento, pero nunca se da por bueno: al abrir se vuelve a pedir
    // todo. Si no, recargar justo después de un cambio podría enseñar lo de antes.
    restoreClient: async () => {
      const kept = await get<PersistedClient>(STORE).catch(() => undefined);
      for (const query of kept?.clientState.queries ?? []) query.state.isInvalidated = true;
      return kept;
    },
    removeClient: () => del(STORE).catch(() => undefined),
  },
  dehydrateOptions: {
    shouldDehydrateQuery: (query) =>
      query.state.status === "success" &&
      query.state.data !== null &&
      !NOT_KEPT.has(String(query.queryKey[0])) &&
      !query.queryKey.includes("replan"),
  },
};

export async function forgetEverything(): Promise<void> {
  client.clear();
  await discard();
}

/** Lo que se necesita para volver a entrar. */
const DOOR = new Set(["me", "config", "invitation"]);

/**
 * Sin sesión no queda copia del trabajo en el dispositivo. Vale también para la que se cierra
 * desde otro sitio porque se ha perdido el portátil: en cuanto se conecte, se borra.
 */
export async function forgetWork(): Promise<void> {
  client.removeQueries({ predicate: ({ queryKey }) => !DOOR.has(String(queryKey[0])) });
  localStorage.removeItem("atalaya.talk");
  await discard();
}
