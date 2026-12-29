// El informe mientras se edita: lo guardado más lo que aún no ha llegado al servidor. Las
// cifras no viajan de vuelta: al guardar, un bloque de datos se nombra por su identificador y
// una frase por el lugar que ocupa en lo guardado.
import type { ReportDetailOut, ReportPatch, ReportStatement, StatementsBlock } from "@/api/schema";
import { newId } from "@/lib/id";

type Block = ReportDetailOut["blocks"][number];
type Edit = NonNullable<ReportPatch["blocks"]>[number];

export interface Line extends ReportStatement {
  /** No cambia mientras se edita; el lugar, con cada guardado. */
  key: string;
  source: number;
  /** Quitada, pero todavía se puede deshacer: el servidor aún la tiene. */
  isGone?: boolean;
}

export interface Facts extends Omit<StatementsBlock, "items"> {
  items: Line[];
}

export type Piece = (Exclude<Block, { type: "statements" }> | Facts) & { id: string; isGone?: boolean };

export interface Doc {
  title: string;
  audience: string;
  pieces: Piece[];
}

export function docOf(report: ReportDetailOut): Doc {
  return {
    title: report.title,
    audience: report.audience,
    pieces: report.blocks.map((block): Piece => {
      const id = block.id ?? newId();
      return block.type === "statements"
        ? { ...block, id, items: block.items.map((item, source) => ({ ...item, source, key: newId() })) }
        : { ...block, id };
    }),
  };
}

export const isWritten = (piece: Piece) => piece.type === "heading" || piece.type === "text";

/** Si tiene algo quitado que todavía se puede deshacer. */
export const hasGone = (doc: Doc) =>
  doc.pieces.some(
    (piece) => piece.isGone || (piece.type === "statements" && piece.items.some((line) => line.isGone)),
  );

// ── Lo que se envía ──────────────────────────────────────────────────────

function editOf(piece: Piece, saved: Piece | undefined): Edit {
  if (piece.type === "heading" || piece.type === "text") {
    return { type: piece.type, id: piece.id, text: piece.text.trim() };
  }
  const edit = { type: "keep" as const, id: piece.id };
  if (piece.type === "chart") {
    return { ...edit, title: piece.title ?? null, width: piece.width ?? "full" };
  }
  if (piece.type !== "statements") return edit;
  // Una frase vacía es que se está volviendo a escribir: mientras tanto queda la que había.
  const before = new Map(
    saved?.type === "statements" ? saved.items.map((line) => [line.key, line.text]) : [],
  );
  return {
    ...edit,
    items: piece.items.map(({ key, source, text }) => ({
      source,
      text: text.trim() || (before.get(key) ?? "—"),
    })),
  };
}

function editsOf(pieces: readonly Piece[], saved: Doc): Edit[] {
  const before = new Map(saved.pieces.map((piece) => [piece.id, piece]));
  return pieces
    .filter((piece) => !(piece.type === "heading" || piece.type === "text") || piece.text.trim())
    .map((piece) => editOf(piece, before.get(piece.id)));
}

/** Cuántos bloques conoce ya el servidor antes de este lugar: los vacíos no se envían. */
export function serverIndex(doc: Doc, index: number): number {
  return editsOf(doc.pieces.slice(0, index), doc).length;
}

/** Lo que falta por guardar, o null si no falta nada. */
export function patchOf(doc: Doc, saved: Doc): Omit<ReportPatch, "version"> | null {
  const patch: Omit<ReportPatch, "version"> = {};
  const title = doc.title.trim();
  if (title && title !== saved.title) patch.title = title;
  if (doc.audience.trim() !== saved.audience) patch.audience = doc.audience.trim();
  const blocks = editsOf(doc.pieces, saved);
  if (JSON.stringify(blocks) !== JSON.stringify(editsOf(saved.pieces, saved))) patch.blocks = blocks;
  return Object.keys(patch).length ? patch : null;
}

// ── Juntar dos versiones ─────────────────────────────────────────────────

export interface Merge {
  /** Lo que hay que enseñar. */
  doc: Doc;
  /** Lo que tiene el servidor, con las mismas claves. */
  saved: Doc;
  /** Cuántas cosas han cambiado a la vez aquí y allí. Se queda lo de aquí. */
  clashes: number;
}

const idsOf = (pieces: readonly Piece[]) => pieces.map((piece) => piece.id);
const isSame = (one: readonly string[], other: readonly string[]) =>
  one.length === other.length && one.every((id, index) => id === other[index]);
const byId = (pieces: readonly Piece[]) => new Map(pieces.map((piece) => [piece.id, piece]));

/** Mete en `list` los que le faltan de `other`, cada uno detrás del que allí va delante. */
function woven(list: readonly string[], other: readonly string[], isWanted: (id: string) => boolean) {
  const result = [...list];
  other.forEach((id, index) => {
    if (result.includes(id) || !isWanted(id)) return;
    const before = other.slice(0, index).findLast((one) => result.includes(one));
    result.splice(before === undefined ? 0 : result.indexOf(before) + 1, 0, id);
  });
  return result;
}

/** Da a cada frase del servidor la clave que ya tenía aquí, para no perder el cursor. */
function named(facts: Facts, base: Piece | undefined, isEcho: boolean): Facts {
  if (base?.type !== "statements") return facts;
  const left = new Set(base.items);
  const same = facts.items.map((line, index) => {
    const match = isEcho ? base.items[index] : [...left].find((one) => one.text === line.text);
    if (match) left.delete(match);
    return match;
  });
  // Mismo número de frases y una retocada en el mismo lugar: es la de antes. Lo que redacta la
  // IA no lleva esa marca: son frases nuevas.
  const isAligned = base.items.length === facts.items.length;
  const items = facts.items.map((line, index) => {
    const place = base.items[index];
    const match = same[index] ?? (isAligned && line.edited && place && left.has(place) ? place : undefined);
    return match ? { ...line, key: match.key } : line;
  });
  return { ...facts, items };
}

/**
 * Junta lo de aquí (`mine`) con lo que llega del servidor, a partir de lo último que los dos
 * tenían en común (`base`). Con `isEcho` es la respuesta a lo que se acaba de enviar.
 */
export function merge(base: Doc, mine: Doc, report: ReportDetailOut, isEcho = false): Merge {
  let clashes = 0;
  function pick(before: string, own: string, other: string): string {
    const isEqual = own.trim() === other.trim();
    // Los espacios del final son de quien está escribiendo: quitárselos junta dos palabras.
    if (own === before) return isEqual ? own : other;
    if (!isEcho && !isEqual && other.trim() !== before.trim()) clashes += 1;
    return own;
  }

  function join(before: Piece | undefined, own: Piece, other: Piece): Piece {
    const isGone = own.isGone ? { isGone: true } : {};
    if (own.type === "heading" || own.type === "text") {
      if (other.type !== own.type) return other;
      const text = before?.type === own.type ? before.text : other.text;
      return { ...other, text: pick(text, own.text, other.text), ...isGone };
    }
    if (own.type === "chart" && other.type === "chart" && before?.type === "chart") {
      return {
        ...other,
        title: own.title === before.title ? (other.title ?? null) : (own.title ?? null),
        width: own.width === before.width ? (other.width ?? "full") : (own.width ?? "full"),
        ...isGone,
      };
    }
    if (own.type === "statements" && other.type === "statements" && before?.type === "statements") {
      return { ...other, items: lines(before.items, own.items, other.items), ...isGone };
    }
    return { ...other, ...isGone };
  }

  function lines(before: readonly Line[], own: readonly Line[], other: readonly Line[]): Line[] {
    const [old, ours] = [
      new Map(before.map((line) => [line.key, line])),
      new Map(own.map((line) => [line.key, line])),
    ];
    // La han quitado allí. Si además se estaba tocando aquí, hay que decirlo.
    const stays = new Set(other.map((line) => line.key));
    if (!isEcho) {
      clashes += own.filter(
        ({ key, text }) => !stays.has(key) && text !== (old.get(key)?.text ?? text),
      ).length;
    }
    // Aquí las frases se retocan y se quitan, pero no cambian de sitio: manda el orden de allí.
    return other.flatMap((now) => {
      const line = ours.get(now.key);
      if (!line) return old.has(now.key) ? [] : [now];
      const text = pick(old.get(now.key)?.text ?? now.text, line.text, now.text);
      return [{ ...now, text, ...(line.isGone ? { isGone: true } : {}) }];
    });
  }

  const [before, own] = [byId(base.pieces), byId(mine.pieces)];
  const theirs = docOf(report);
  theirs.pieces = theirs.pieces.map((piece) =>
    piece.type === "statements" ? { ...piece, ...named(piece, before.get(piece.id), isEcho) } : piece,
  );
  const other = byId(theirs.pieces);

  const [b, m, t] = [idsOf(base.pieces), idsOf(mine.pieces), idsOf(theirs.pieces)];
  const order = isSame(b, m) && !isEcho ? woven(t, m, () => true) : woven(m, t, (id) => !before.has(id));
  const pieces = order.flatMap((id): Piece[] => {
    const [ours, now, old] = [own.get(id), other.get(id), before.get(id)];
    if (!ours) return now ? [now] : [];
    if (now) return [join(old, ours, now)];
    // No está allí: es nueva de aquí, o la han quitado. Lo que se estaba escribiendo se queda.
    const isMine = !old || isEcho || (isWritten(ours) && JSON.stringify(ours) !== JSON.stringify(old));
    return isMine ? [ours] : [];
  });

  const doc: Doc = {
    title: pick(base.title, mine.title, theirs.title),
    audience: pick(base.audience, mine.audience, theirs.audience),
    pieces,
  };
  return { doc, saved: theirs, clashes };
}
