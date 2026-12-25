// Guardado automático de un informe. Los cambios se ven al momento y salen hacia el servidor
// de uno en uno, porque cada guardado necesita la versión que dejó el anterior.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useBeforeUnload } from "react-router";
import { ApiError, api, errorText } from "@/api/client";
import { q } from "@/api/queries";
import type { ReportDetailOut, ReportPatch } from "@/api/schema";
import { toast } from "@/ui/toast";
import { type Doc, docOf, merge, patchOf } from "./draft";

/** Lo que se espera a que se deje de escribir. */
const PAUSE = 900;
const TRIES = 3;

export type SaveState = "saved" | "pending" | "saving" | "offline" | "failed";

export interface Snapshot {
  doc: Doc;
  state: SaveState;
  error: string | null;
}

interface Server {
  patch: (body: ReportPatch) => Promise<ReportDetailOut>;
  load: () => Promise<ReportDetailOut>;
  /** Hay una versión nueva confirmada. */
  onReport: (report: ReportDetailOut) => void;
  /** Otra persona ha cambiado lo mismo a la vez. */
  onClash: () => void;
}

export function createEditing(report: ReportDetailOut, server: Server) {
  let version = report.version;
  let saved = docOf(report);
  let snapshot: Snapshot = { doc: saved, state: "saved", error: null };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let queue: Promise<unknown> = Promise.resolve();
  const listeners = new Set<() => void>();

  function show(next: Partial<Snapshot>) {
    snapshot = { ...snapshot, ...next };
    for (const listener of listeners) listener();
  }

  function adopt(base: Doc, next: ReportDetailOut, isEcho = false) {
    const merged = merge(base, snapshot.doc, next, isEcho);
    version = next.version;
    saved = merged.saved;
    show({ doc: merged.doc });
    if (merged.clashes) server.onClash();
    server.onReport(next);
  }

  function turn<T>(task: () => Promise<T>): Promise<T> {
    const result = queue.then(task);
    queue = result.catch(() => undefined);
    return result;
  }

  /** Si alguien ha guardado en medio, junta su versión con esta y vuelve a intentarlo. */
  async function upToDate<T>(call: () => Promise<T>): Promise<T> {
    for (let tries = 1; ; tries += 1) {
      try {
        return await call();
      } catch (error) {
        if (tries >= TRIES || !(error instanceof ApiError) || error.code !== "version") throw error;
        adopt(saved, await server.load());
      }
    }
  }

  async function save(): Promise<void> {
    if (!patchOf(snapshot.doc, saved)) return show({ state: "saved", error: null });
    show({ state: "saving" });
    try {
      await upToDate(async () => {
        const patch = patchOf(snapshot.doc, saved);
        if (!patch) return;
        const sent = snapshot.doc;
        adopt(sent, await server.patch({ ...patch, version }), true);
      });
    } catch (error) {
      const isOffline = error instanceof ApiError && error.isOffline;
      show({ state: isOffline ? "offline" : "failed", error: errorText(error) });
      throw error;
    }
    // Mientras se guardaba se ha podido seguir escribiendo.
    if (patchOf(snapshot.doc, saved)) schedule();
    else show({ state: "saved", error: null });
  }

  function schedule() {
    clearTimeout(timer);
    if (snapshot.state !== "saving") show({ state: "pending" });
    timer = setTimeout(() => void flush().catch(() => undefined), PAUSE);
  }

  /** Guarda ya lo que falte. */
  function flush(): Promise<void> {
    clearTimeout(timer);
    return turn(save);
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    get: () => snapshot,
    change(edit: (doc: Doc) => Doc) {
      show({ doc: edit(snapshot.doc) });
      if (patchOf(snapshot.doc, saved)) schedule();
      else if (snapshot.state === "pending") {
        clearTimeout(timer);
        show({ state: "saved", error: null });
      }
    },
    flush,
    /** Lo que llega por otro lado: otra persona, o la IA que ha terminado de redactar. */
    receive(next: ReportDetailOut): Promise<void> {
      return turn(async () => {
        if (next.version > version) adopt(saved, next);
      });
    },
    /** Una orden sobre el informe entero, con todo lo anterior ya guardado. */
    order(call: (version: number, doc: Doc) => Promise<ReportDetailOut>): Promise<ReportDetailOut> {
      clearTimeout(timer);
      return turn(async () => {
        await save();
        return upToDate(async () => {
          const next = await call(version, saved);
          adopt(saved, next);
          return next;
        });
      });
    },
  };
}

export type Editing = ReturnType<typeof createEditing>;

export function useEditing(report: ReportDetailOut): Snapshot & { editing: Editing } {
  const client = useQueryClient();
  const [editing] = useState(() => {
    const path = { report_id: report.id };
    return createEditing(report, {
      patch: (body) => api.patch("/reports/{report_id}", { path, body }),
      load: () => api.get("/reports/{report_id}", { path }),
      onReport: (next) => client.setQueryData(q.report(report.id).queryKey, next),
      onClash: () =>
        toast("Otra persona ha cambiado el mismo texto a la vez. Se ha quedado el tuyo.", { isError: true }),
    });
  });
  const snapshot = useSyncExternalStore(editing.subscribe, editing.get);

  useEffect(() => void editing.receive(report), [editing, report]);
  useEffect(() => {
    const flush = () => void editing.flush().catch(() => undefined);
    addEventListener("online", flush);
    return () => {
      removeEventListener("online", flush);
      flush();
    };
  }, [editing]);
  useBeforeUnload((event) => {
    if (snapshot.state !== "saved") event.preventDefault();
  });
  return { editing, ...snapshot };
}
