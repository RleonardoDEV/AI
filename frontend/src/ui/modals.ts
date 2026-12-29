import { type RefObject, useLayoutEffect } from "react";
import { createStore } from "@/lib/store";

type Modal = RefObject<HTMLDialogElement | null>;

/**
 * Las ventanas modales abiertas, de la primera a la última. Mientras hay una, lo que queda fuera
 * no se puede pulsar ni lo lee un lector de pantalla: quien avise de algo tiene que saberlo.
 */
export const modals = createStore<readonly Modal[]>([]);

/** Apunta la ventana mientras exista. Devuelve si es la de delante. */
export function useModal(dialog: Modal): boolean {
  useLayoutEffect(() => {
    modals.set([...modals.get(), dialog]);
    return () => modals.set(modals.get().filter((one) => one !== dialog));
  }, [dialog]);
  return modals.use().at(-1) === dialog;
}

/** Lo que está abierto encima de lo demás. Un menú va por delante: abrir una ventana los cierra. */
export function frontLayer(): HTMLElement | null {
  const menus = document.querySelectorAll<HTMLElement>("[popover]:not([popover=manual]):popover-open");
  return [...menus].at(-1) ?? modals.get().at(-1)?.current ?? null;
}

/** Cierra lo de delante igual que Escape: la ventana que tenga algo sin guardar, pregunta. */
export function closeFrontLayer(): boolean {
  const layer = frontLayer();
  if (!layer) return false;
  if (layer.hasAttribute("popover")) layer.hidePopover();
  else if (layer.dispatchEvent(new Event("cancel", { cancelable: true })))
    (layer as HTMLDialogElement).close();
  return true;
}
