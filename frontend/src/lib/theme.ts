// El tema vive en `<meta name="color-scheme">`: el CSS lo lee de ahí y el guion de
// `index.html` lo pone antes de pintar nada, para que no haya un fogonazo.
import { useSyncExternalStore } from "react";

export type Theme = "system" | "light" | "dark";
const KEY = "color-scheme";
const listeners = new Set<() => void>();

function read(): Theme {
  try {
    const saved = localStorage.getItem(KEY);
    return saved === "light" || saved === "dark" ? saved : "system";
  } catch {
    return "system";
  }
}

function apply(theme: Theme) {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]');
  if (meta) meta.content = theme === "system" ? "light dark" : theme;
  // El color de la barra del navegador acompaña al tema elegido, no al del sistema.
  for (const bar of document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')) {
    const own = bar.media.includes("dark") ? "dark" : "light";
    bar.content = (theme === "system" ? own : theme) === "dark" ? "#0b0b0b" : "#f4f6f6";
  }
  for (const listener of listeners) listener();
}

export function setTheme(theme: Theme): void {
  try {
    if (theme === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
  } catch {
    // Se aplica igual, aunque no se pueda recordar.
  }
  apply(theme);
}

export function useTheme(): Theme {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, read);
}

/** Aplica el tema al arrancar y sigue los cambios hechos en otra pestaña. */
export function watchTheme(): void {
  apply(read());
  addEventListener("storage", (event) => {
    if (event.key === KEY) apply(read());
  });
}
