// Identificarse con la cuenta de Microsoft: se sale de la aplicación y se vuelve. Con
// Microsoft habla el servidor; aquí no llega ningún token.
import { forgetEverything } from "@/api/cache";
import { api } from "@/api/client";
import type { EntraStartIn } from "@/api/schema";

const PROBLEMS: Record<string, string> = {
  cancelled: "Has cancelado el inicio de sesión de Microsoft.",
  expired: "Se ha pasado el tiempo para iniciar sesión. Empieza otra vez.",
  failed:
    "Microsoft no ha confirmado quién eres. Inténtalo otra vez y, si se repite, díselo a quien administra el espacio.",
  unavailable: "Microsoft no responde. Prueba dentro de un momento.",
  no_access: "Esa cuenta no tiene acceso a este espacio. Pide una invitación a quien lo administra.",
  invitation: "La invitación ya no sirve: ha caducado o ya se ha usado. Pide otra.",
  taken: "Con esa cuenta de Microsoft ya entra otra persona de este espacio. Elige la tuya.",
  email:
    "Ya hay una cuenta con tu correo sin unir a la de Microsoft. Pide una invitación nueva a quien administra el espacio y se unirán.",
};

const PARAM = "signin";

/** Con qué problema se ha vuelto de Microsoft. Se quita de la dirección: recargar no lo repite. */
function read(): string | null {
  const url = new URL(location.href);
  const reason = url.searchParams.get(PARAM);
  if (reason === null) return null;
  url.searchParams.delete(PARAM);
  history.replaceState(history.state, "", url);
  return PROBLEMS[reason] ?? PROBLEMS.failed ?? null;
}

let problem = read();

export const signInProblem = (): string | null => problem;

export function forgetSignInProblem(): void {
  problem = null;
}

/** Lleva a Microsoft. Al terminar se vuelve a la pantalla en la que se estaba. */
export async function goToMicrosoft(body: Omit<EntraStartIn, "next"> = {}): Promise<void> {
  const next = body.invitation ? "/" : `${location.pathname}${location.search}`;
  const { url } = await api.post("/auth/entra/start", { body: { ...body, next } });
  // Quien vuelva puede ser otra persona: en este navegador no espera nada de la anterior.
  await forgetEverything();
  location.assign(url);
  // El botón sigue ocupado mientras cambia de página, y se libera si se vuelve atrás.
  await new Promise((resolve) => addEventListener("pageshow", resolve, { once: true }));
}
