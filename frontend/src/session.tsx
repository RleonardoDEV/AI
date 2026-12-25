import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext, useEffect, useRef } from "react";
import { forgetEverything, forgetWork } from "@/api/cache";
import { api, sessionEnded } from "@/api/client";
import { useLiveUpdates } from "@/api/live";
import { q } from "@/api/queries";
import type { MeOut, SessionOut } from "@/api/schema";
import { isNative, setSessionToken, showBadge } from "@/lib/platform";
import { forgetSignInProblem, signInProblem } from "@/lib/signin";
import { Failure } from "@/ui/page";
import { toast } from "@/ui/toast";

const MeContext = createContext<MeOut | null>(null);

/** Quien usa la aplicación. Solo existe dentro de una sesión abierta. */
export function useMe(): MeOut {
  const me = useContext(MeContext);
  if (!me) throw new Error("useMe solo se puede usar con la sesión abierta.");
  return me;
}

/** Si aquí se entra con la cuenta de Microsoft, y no con una contraseña propia. */
export function useMicrosoft(): boolean {
  return useQuery(q.config()).data?.auth === "entra";
}

export function SessionGate({ entry, children }: { entry: ReactNode; children: ReactNode }) {
  const client = useQueryClient();
  const me = useQuery(q.me());

  useEffect(() => {
    const end = () => client.setQueryData(q.me().queryKey, null);
    sessionEnded.addEventListener("end", end);
    return () => sessionEnded.removeEventListener("end", end);
  }, [client]);

  const isOut = me.data === null;
  useEffect(() => {
    if (isOut) void forgetWork();
  }, [isOut]);

  // La sesión es del navegador, no de la pestaña: en otra puede haber entrado otra persona.
  const id = me.data?.id;
  const known = useRef(id);
  useEffect(() => {
    const hasChanged = known.current !== undefined && id !== undefined && known.current !== id;
    known.current = id;
    if (hasChanged) void forgetEverything().then(() => location.reload());
  }, [id]);

  if (me.data) {
    return (
      <MeContext value={me.data}>
        <Live />
        {children}
      </MeContext>
    );
  }
  // En la aplicación nativa, si el servidor no contesta hay que poder indicar otro.
  if (isOut || (isNative && me.isError)) return entry;
  if (me.isError) {
    return (
      <main className="mx-auto max-w-lg p-6 pt-24">
        <Failure error={me.error} retry={() => void me.refetch()} />
      </main>
    );
  }
  return <div aria-busy="true" />;
}

function Live() {
  useLiveUpdates();
  useEffect(() => {
    // Se ha vuelto de Microsoft sin poder entrar, pero la sesión de antes sigue abierta.
    const problem = signInProblem();
    forgetSignInProblem();
    if (problem) toast(problem, { isError: true });
  }, []);
  return null;
}

/** Guarda la sesión recién abierta y descarta lo que hubiera de otra. */
export function useEnter(): (session: SessionOut) => Promise<void> {
  const client = useQueryClient();
  return async (session) => {
    forgetSignInProblem();
    setSessionToken(session.token ?? null);
    const previous = client.getQueryData(q.me().queryKey);
    if (previous && previous.id !== session.me.id) await forgetEverything();
    client.setQueryData(q.me().queryKey, session.me);
    void client.invalidateQueries({ queryKey: q.config().queryKey });
  };
}

export async function leave(): Promise<void> {
  // Aunque el servidor no conteste, en este dispositivo no queda nada.
  await api.post("/auth/logout").catch(() => undefined);
  setSessionToken(null);
  localStorage.removeItem("atalaya.talk");
  showBadge(0);
  await forgetEverything();
  location.assign("/");
}
