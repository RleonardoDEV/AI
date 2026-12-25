// Medir un rótulo antes de dibujarlo: así se sabe si cabe, si hay que recortarlo
// o si es mejor no ponerlo.
import { useSyncExternalStore } from "react";

const FAMILY = '"Archivo", "Helvetica Neue", Arial, sans-serif';
// El mismo espaciado que `body`: el espacio de esta letra es muy estrecho.
const WORD_SPACING = 0.045;

const widths = new Map<string, number>();
const watchers = new Set<() => void>();
let version = 0;
let context: CanvasRenderingContext2D | null | undefined;

function remeasure() {
  widths.clear();
  version++;
  for (const watcher of watchers) watcher();
}

if (typeof document !== "undefined" && document.fonts) {
  void document.fonts.load(`400 12px ${FAMILY}`).then(remeasure, () => {});
}

export interface Face {
  size?: number;
  isStrong?: boolean;
  isFigures?: boolean;
}

export function textWidth(text: string, { size = 12, isStrong, isFigures }: Face = {}): number {
  // Con cifras de ancho fijo todas ocupan lo que un cero.
  const shown = isFigures ? text.replace(/\d/g, "0") : text;
  const key = `${isStrong ? 1 : 0}${shown}`;
  let width = widths.get(key);
  if (width === undefined) {
    context ??= document.createElement("canvas").getContext?.("2d") ?? null;
    if (context) {
      context.font = `${isStrong ? 600 : 400} 100px ${FAMILY}`;
      width = context.measureText(shown).width / 100;
    } else {
      width = shown.length * 0.52;
    }
    width += (shown.match(/[ \u00a0]/g)?.length ?? 0) * WORD_SPACING;
    widths.set(key, width);
  }
  return width * size;
}

/** Recorta con puntos suspensivos lo que no cabe. */
export function shorten(text: string, width: number, face: Face = {}): string {
  if (textWidth(text, face) <= width) return text;
  let low = 0;
  let high = text.length;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (textWidth(`${text.slice(0, middle).trimEnd()}…`, face) <= width) low = middle;
    else high = middle - 1;
  }
  return `${text.slice(0, low).replace(/[ ,.;:·]+$/, "")}…`;
}

/**
 * Cuánto mide de verdad la letra frente a la normal, y una marca que cambia cuando
 * llega la tipografía. El dibujo se calcula con ello para crecer con el texto.
 */
export function useTypeSize(): { u: number; version: number } {
  const current = useSyncExternalStore(
    (watcher) => {
      watchers.add(watcher);
      return () => watchers.delete(watcher);
    },
    () => version,
  );
  const size = Number.parseFloat(getComputedStyle(document.documentElement).fontSize);
  return { u: (size || 16) / 16, version: current };
}
