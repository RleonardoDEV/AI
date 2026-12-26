// Que la aplicación abra sin conexión, y que se entere de que hay una versión nueva.

import { toast } from "@/ui/toast";
import { APP_NAME } from "./brand";
import { isNative } from "./platform";

const HOUR = 3_600_000;
const RELOADED = "atalaya.reloaded";

function offer(worker: ServiceWorker) {
  toast(`Hay una versión nueva de ${APP_NAME}.`, {
    isSticky: true,
    action: {
      label: "Actualizar",
      run: () => {
        // Solo se recarga esta pestaña: en otra puede haber algo a medio escribir.
        navigator.serviceWorker.addEventListener("controllerchange", () => location.reload(), { once: true });
        worker.postMessage("update");
      },
    },
  });
}

export async function watchUpdates(): Promise<void> {
  if (!import.meta.env.PROD || isNative || !("serviceWorker" in navigator)) return;
  let registration: ServiceWorkerRegistration;
  try {
    registration = await navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" });
  } catch {
    // En una ventana privada puede no estar permitido: todo funciona, salvo sin conexión.
    return;
  }
  if (registration.waiting) offer(registration.waiting);
  registration.addEventListener("updatefound", () => {
    const worker = registration.installing;
    worker?.addEventListener("statechange", () => {
      // Sin una versión anterior al mando es la primera visita, no una actualización.
      if (worker.state === "installed" && navigator.serviceWorker.controller) offer(worker);
    });
  });
  // Una pestaña puede pasar días abierta.
  let checked = Date.now();
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || Date.now() - checked < HOUR) return;
    checked = Date.now();
    void registration.update().catch(() => undefined);
  });
}

/**
 * Si el servidor ya tiene otra versión, el fichero de una pantalla que aún no se había abierto
 * puede no existir. Se carga la versión nueva, una sola vez para no quedarse dando vueltas, y
 * en la pantalla a la que se iba.
 */
export function reloadWhenOutdated(heading: () => string | null): void {
  addEventListener("vite:preloadError", (event) => {
    const last = Number(sessionStorage.getItem(RELOADED));
    if (!navigator.onLine || Date.now() - last < 60_000) return;
    sessionStorage.setItem(RELOADED, String(Date.now()));
    event.preventDefault();
    const path = heading();
    if (path) location.assign(path);
    else location.reload();
  });
}
