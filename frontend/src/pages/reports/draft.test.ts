import { describe, expect, it } from "vitest";
import type { ReportDetailOut } from "@/api/schema";
import { type Doc, docOf, type Facts, merge, type Piece, patchOf, serverIndex } from "./draft";

type Block = ReportDetailOut["blocks"][number];

const heading = (id: string, text: string): Block => ({ type: "heading", id, text });
const text = (id: string, body: string): Block => ({ type: "text", id, text: body });
const facts = (id: string, ...lines: string[]): Block => ({
  type: "statements",
  id,
  as_of: "2026-12-21",
  recipe: { kind: "topic", topic: "summary" },
  items: lines.map((line) => ({ text: line, claim_type: "FACT", evidence_ids: [] })),
});
const retouched = (block: Block, index: number): Block =>
  block.type === "statements"
    ? { ...block, items: block.items.map((line, i) => (i === index ? { ...line, edited: true } : line)) }
    : block;
const chart = (id: string, title: string | null = null): Block => ({
  type: "chart",
  id,
  as_of: "2026-12-21",
  caption: "",
  title,
  width: "half",
  recipe: { kind: "chart", chart: "progress_trend" },
  data: { type: "line", title: title ?? "Avance" } as never,
});
const report = (...blocks: Block[]) =>
  ({ title: "Informe", audience: "Dirección", version: 1, blocks }) as ReportDetailOut;

const change = (doc: Doc, id: string, edit: (piece: Piece) => Piece): Doc => ({
  ...doc,
  pieces: doc.pieces.map((piece) => (piece.id === id ? edit(piece) : piece)),
});
const write = (doc: Doc, id: string, body: string) =>
  change(doc, id, (piece) => ({ ...piece, text: body }) as Piece);
const writeLine = (doc: Doc, id: string, index: number, body: string) =>
  change(doc, id, (piece) => {
    const { items } = piece as Facts;
    return {
      ...piece,
      items: items.map((line, i) => (i === index ? { ...line, text: body } : line)),
    } as Piece;
  });
const dropLine = (doc: Doc, id: string, index: number) =>
  change(
    doc,
    id,
    (piece) => ({ ...piece, items: (piece as Facts).items.filter((_, i) => i !== index) }) as Piece,
  );
const linesOf = (doc: Doc, id: string) => (doc.pieces.find((piece) => piece.id === id) as Facts).items;
const texts = (doc: Doc) => doc.pieces.map((piece) => ("text" in piece ? piece.text : piece.id));

describe("lo que se envía", () => {
  it("no manda nada si no ha cambiado nada", () => {
    const saved = docOf(report(heading("a1", "Hola"), facts("b1", "Uno", "Dos")));
    expect(patchOf(saved, saved)).toBeNull();
    // Un espacio de más mientras se escribe tampoco es un cambio.
    expect(patchOf(write(saved, "a1", "Hola "), saved)).toBeNull();
  });

  it("nombra los datos sin devolverlos y omite lo que está vacío", () => {
    const saved = docOf(report(facts("b1", "Uno", "Dos"), chart("c1"), text("t1", "")));
    const doc = dropLine(writeLine(saved, "b1", 1, " Dos y medio "), "b1", 0);
    expect(patchOf(doc, saved)).toEqual({
      blocks: [
        { type: "keep", id: "b1", items: [{ source: 1, text: "Dos y medio" }] },
        { type: "keep", id: "c1", title: null, width: "half" },
      ],
    });
  });

  it("una frase vacía a medio escribir no se borra", () => {
    const saved = docOf(report(facts("b1", "Uno", "Dos")));
    expect(patchOf(writeLine(saved, "b1", 0, ""), saved)).toBeNull();
  });

  it("no deja el título en blanco", () => {
    const saved = docOf(report());
    expect(patchOf({ ...saved, title: "  " }, saved)).toBeNull();
    expect(patchOf({ ...saved, title: "Otro", audience: "" }, saved)).toEqual({
      title: "Otro",
      audience: "",
    });
  });

  it("cuenta el lugar como lo cuenta el servidor", () => {
    const doc = docOf(report(heading("a1", "Hola"), text("t1", ""), facts("b1", "Uno")));
    expect(serverIndex(doc, 2)).toBe(1);
    expect(serverIndex(doc, 3)).toBe(2);
  });
});

describe("la respuesta a lo que se acaba de guardar", () => {
  it("no toca lo que se ha seguido escribiendo ni quita el espacio final", () => {
    const saved = docOf(report(text("t1", "Hola"), text("t2", "Otro")));
    const sent = write(write(saved, "t1", "Hola a "), "t2", "Otro más ");
    const now = write(sent, "t1", "Hola a todos");
    const { doc, clashes } = merge(sent, now, report(text("t1", "Hola a"), text("t2", "Otro más")), true);
    expect(texts(doc)).toEqual(["Hola a todos", "Otro más "]);
    expect(clashes).toBe(0);
  });

  it("vuelve a numerar las frases sin cambiarles la clave", () => {
    const saved = docOf(report(facts("b1", "Uno", "Dos", "Tres")));
    const sent = dropLine(saved, "b1", 0);
    const { doc, saved: next } = merge(sent, sent, report(facts("b1", "Dos", "Tres")), true);
    expect(linesOf(doc, "b1").map((line) => line.source)).toEqual([0, 1]);
    expect(linesOf(doc, "b1").map((line) => line.key)).toEqual(linesOf(sent, "b1").map((line) => line.key));
    expect(patchOf(doc, next)).toBeNull();
  });

  it("conserva un título nuevo que todavía está vacío", () => {
    const sent = docOf(report(text("t1", "Hola"), heading("h1", "")));
    const { doc } = merge(sent, sent, report(text("t1", "Hola")), true);
    expect(doc.pieces.map((piece) => piece.id)).toEqual(["t1", "h1"]);
  });

  it("acepta lo que el servidor ha limpiado", () => {
    const saved = docOf(report(facts("b1", "Uno")));
    const sent = writeLine(saved, "b1", 0, "**Uno** más");
    const { doc, clashes } = merge(sent, sent, report(facts("b1", "Uno más")), true);
    expect(linesOf(doc, "b1")[0]?.text).toBe("Uno más");
    expect(clashes).toBe(0);
  });
});

describe("lo que cambia otra persona", () => {
  const saved = docOf(report(heading("a1", "Hola"), facts("b1", "Uno", "Dos"), chart("c1")));

  it("se junta con lo de aquí si no es lo mismo", () => {
    const mine = writeLine(saved, "b1", 1, "Dos y medio");
    const theirs = report(heading("a1", "Buenos días"), facts("b1", "Uno", "Dos"), chart("c1", "Ritmo"));
    const { doc, saved: next, clashes } = merge(saved, mine, theirs);
    expect(texts(doc)[0]).toBe("Buenos días");
    expect(linesOf(doc, "b1").map((line) => line.text)).toEqual(["Uno", "Dos y medio"]);
    expect(doc.pieces[2]).toMatchObject({ title: "Ritmo" });
    expect(clashes).toBe(0);
    expect(patchOf(doc, next)?.blocks?.[1]).toMatchObject({ items: [{ source: 0 }, { source: 1 }] });
  });

  it("si los dos cambian lo mismo se queda lo de aquí y se avisa", () => {
    const { doc, clashes } = merge(saved, write(saved, "a1", "Mío"), report(heading("a1", "Suyo")));
    expect(texts(doc)[0]).toBe("Mío");
    expect(clashes).toBe(1);
  });

  it("mete lo nuevo en su sitio aunque aquí se haya cambiado el orden", () => {
    const mine: Doc = { ...saved, pieces: [...saved.pieces].reverse() };
    const theirs = report(heading("a1", "Hola"), text("t9", "Nuevo"), facts("b1", "Uno", "Dos"), chart("c1"));
    expect(merge(saved, mine, theirs).doc.pieces.map((piece) => piece.id)).toEqual(["c1", "b1", "a1", "t9"]);
    expect(merge(saved, saved, theirs).doc.pieces.map((piece) => piece.id)).toEqual(["a1", "t9", "b1", "c1"]);
  });

  it("lo que quita desaparece, salvo que se estuviera escribiendo", () => {
    expect(merge(saved, saved, report(chart("c1"))).doc.pieces.map((piece) => piece.id)).toEqual(["c1"]);
    const mine = write(saved, "a1", "Hola de nuevo");
    expect(merge(saved, mine, report(chart("c1"))).doc.pieces.map((piece) => piece.id)).toEqual(["a1", "c1"]);
  });

  it("una frase que retoca se queda en su lugar", () => {
    const base = docOf(report(facts("b1", "Uno", "Dos", "Tres")));
    const theirs = report(retouched(facts("b1", "Uno, mejor", "Dos", "Tres"), 0));
    const { doc, clashes } = merge(base, writeLine(base, "b1", 2, "Tres mío"), theirs);
    expect(linesOf(doc, "b1").map((line) => line.text)).toEqual(["Uno, mejor", "Dos", "Tres mío"]);
    expect(linesOf(doc, "b1").map((line) => line.key)).toEqual(linesOf(base, "b1").map((line) => line.key));
    expect(clashes).toBe(0);
  });

  it("si los dos retocan la misma frase se queda la de aquí y se avisa", () => {
    const base = docOf(report(facts("b1", "Uno", "Dos")));
    const theirs = report(retouched(facts("b1", "Uno suyo", "Dos"), 0));
    const { doc, clashes } = merge(base, writeLine(base, "b1", 0, "Uno mío"), theirs);
    expect(linesOf(doc, "b1").map((line) => line.text)).toEqual(["Uno mío", "Dos"]);
    expect(clashes).toBe(1);
  });

  it("un apartado redactado de nuevo por la IA sustituye las frases", () => {
    const { doc, clashes } = merge(saved, saved, report(facts("b1", "Resumen nuevo")));
    expect(linesOf(doc, "b1").map((line) => line.text)).toEqual(["Resumen nuevo"]);
    expect(clashes).toBe(0);
  });

  it("lo quitado que aún se puede deshacer sigue marcado", () => {
    const mine = change(saved, "c1", (piece) => ({ ...piece, isGone: true }));
    const { doc } = merge(saved, mine, report(heading("a1", "Otro"), facts("b1", "Uno", "Dos"), chart("c1")));
    expect(doc.pieces[2]).toMatchObject({ id: "c1", isGone: true });
  });
});
