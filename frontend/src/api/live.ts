// Lo que otra persona cambia se ve aquí sin recargar. El servidor solo dice qué ha cambiado;
// los datos se vuelven a pedir con los permisos de quien mira.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { ApiError, send } from "./client";
import { touched } from "./queries";
import { readEvents } from "./stream";

const HIDDEN_MS = 30_000;

export function useLiveUpdates(): void {
  const client = useQueryClient();
  useEffect(() => {
    let connection: AbortController | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let hidden: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    let hasConnected = false;

    // Un cambio suele traer varios avisos seguidos: se juntan antes de volver a pedir.
    const waiting = new Map<string, readonly unknown[]>();
    let flush: ReturnType<typeof setTimeout> | undefined;
    function mark(event: string, project: string | null) {
      for (const key of touched(event, project)) waiting.set(JSON.stringify(key), key);
      clearTimeout(flush);
      flush = setTimeout(() => {
        for (const queryKey of waiting.values()) void client.invalidateQueries({ queryKey });
        waiting.clear();
      }, 250);
    }

    async function connect() {
      if (connection) return;
      const current = new AbortController();
      connection = current;
      try {
        const response = await send("get", "/events", { signal: current.signal });
        for await (const { name, data } of readEvents(response)) {
          if (name === "ready") {
            failures = 0;
            // Tras un corte puede haberse perdido algo.
            if (hasConnected) mark("resync", null);
            hasConnected = true;
          } else {
            mark(name, (data as { project_id: string | null }).project_id);
          }
        }
      } catch (error) {
        if (current.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) return;
      }
      if (connection !== current) return;
      connection = null;
      failures += 1;
      // Reintentos cada vez más espaciados y con algo de azar, para no volver todos a la vez.
      const delay = Math.min(60_000, 1000 * 2 ** Math.min(failures, 6)) * (0.7 + Math.random() * 0.6);
      retry = setTimeout(() => void connect(), delay);
    }

    function disconnect() {
      clearTimeout(retry);
      connection?.abort();
      connection = null;
    }

    // Una pestaña que nadie mira no necesita la conexión: el navegador solo permite unas pocas.
    function onVisibility() {
      clearTimeout(hidden);
      if (document.hidden) hidden = setTimeout(disconnect, HIDDEN_MS);
      else void connect();
    }

    void connect();
    document.addEventListener("visibilitychange", onVisibility);
    addEventListener("online", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      removeEventListener("online", onVisibility);
      clearTimeout(hidden);
      clearTimeout(flush);
      disconnect();
    };
  }, [client]);
}
