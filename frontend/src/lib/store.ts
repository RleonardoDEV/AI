import { useSyncExternalStore } from "react";

/** Un valor compartido por toda la aplicación, recordado en este dispositivo si se le da clave. */
export function createStore<T>(initial: T, key?: string) {
  let value = initial;
  if (key) {
    try {
      const saved = localStorage.getItem(key);
      if (saved !== null) value = JSON.parse(saved) as T;
    } catch {
      // Sin acceso al almacenamiento se empieza por el valor de fábrica.
    }
  }
  const listeners = new Set<() => void>();
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };
  const get = () => value;
  return {
    get,
    subscribe,
    set(next: T) {
      value = next;
      try {
        if (key) localStorage.setItem(key, JSON.stringify(next));
      } catch {
        // Vale para esta sesión aunque no se pueda recordar.
      }
      for (const listener of listeners) listener();
    },
    use: () => useSyncExternalStore(subscribe, get),
  };
}
