import { useId, useLayoutEffect } from "react";
import { createStore } from "@/lib/store";

/**
 * Las ventanas modales abiertas, de la primera a la última. Mientras hay una, lo que queda fuera
 * no se puede pulsar ni lo lee un lector de pantalla: quien avise de algo tiene que saberlo.
 */
export const modals = createStore<readonly string[]>([]);

/** Apunta la ventana mientras exista. Devuelve si es la de delante. */
export function useModal(): boolean {
  const id = useId();
  useLayoutEffect(() => {
    modals.set([...modals.get(), id]);
    return () => modals.set(modals.get().filter((one) => one !== id));
  }, [id]);
  return modals.use().at(-1) === id;
}
