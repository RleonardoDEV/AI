import { fold } from "./format";

export interface Piece {
  text: string;
  isHit: boolean;
}

/** Palabras que no ayudan a encontrar nada: señalarlas llenaría el texto de marcas. */
const COMMON = new Set("a al con de del el en es la las lo los o para por que se su un una y".split(" "));

/** Trocea un texto señalando las palabras buscadas, sin mirar tildes ni mayúsculas. */
export function highlight(text: string, query: string): Piece[] {
  const wanted = fold(query)
    .split(/[^\p{L}\p{N}]+/u)
    .filter((word) => word.length > 1 && !COMMON.has(word))
    // «incidencias» también señala «incidencia».
    .map((word) => (word.length > 4 ? word.replace(/(es|s)$/, "") : word));
  if (!wanted.length) return [{ text, isHit: false }];
  const pieces: Piece[] = [];
  for (const part of text.split(/([\p{L}\p{N}]+)/u)) {
    if (!part) continue;
    const isHit = wanted.some((word) => fold(part).startsWith(word));
    const last = pieces.at(-1);
    if (last && last.isHit === isHit) last.text += part;
    else pieces.push({ text: part, isHit });
  }
  return pieces;
}
