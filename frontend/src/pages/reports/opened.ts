import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore } from "react";
import { ApiError, api, isReachable, sessionEnded } from "@/api/client";
import { q } from "@/api/queries";
import type { ReportDetailOut } from "@/api/schema";
import { toast } from "@/ui/toast";
import { createEditing, type Editing, type Snapshot } from "./editing";

/**
 * Los informes que se han abierto. Pasar a otra pantalla no pierde lo que está a medias: lo que
 * no se pudo guardar sale cuando el servidor vuelve, y al regresar todo sigue como se dejó.
 */
const opened = new Map<string, Editing>();

async function finish(id: string, editing: Editing): Promise<void> {
  try {
    await editing.flush();
  } catch (error) {
    // Lo han borrado o ya no se puede cambiar: no hay dónde guardarlo.
    const isLost = error instanceof ApiError && (error.status === 403 || error.status === 404);
    if (isLost && opened.get(id) === editing) opened.delete(id);
  }
}
const finishAll = () => {
  for (const [id, editing] of opened) void finish(id, editing);
};

addEventListener("online", finishAll);
isReachable.subscribe(() => isReachable.get() && finishAll());
// Quien entre después en este dispositivo no hereda lo que otra persona dejó a medias.
sessionEnded.addEventListener("end", () => opened.clear());
addEventListener("beforeunload", (event) => {
  if ([...opened.values()].some((editing) => editing.get().state !== "saved")) event.preventDefault();
});

export function useEditing(report: ReportDetailOut): Snapshot & { editing: Editing } {
  const client = useQueryClient();
  const [editing] = useState(() => {
    const before = opened.get(report.id);
    if (before && !before.isSettled()) return before;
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
    opened.set(report.id, editing);
    return () => void finish(report.id, editing);
  }, [editing, report.id]);
  return { editing, ...snapshot };
}
