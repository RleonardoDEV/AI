import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import type { ReportDetailOut, ReportPatch } from "@/api/schema";
import type { Doc } from "./draft";
import { createEditing } from "./editing";

const first = {
  title: "Informe",
  audience: "",
  version: 1,
  blocks: [
    { type: "text", id: "t1", text: "Hola" },
    { type: "text", id: "t2", text: "Adiós" },
  ],
} as ReportDetailOut;

const write = (id: string, text: string) => (doc: Doc) =>
  ({ ...doc, pieces: doc.pieces.map((piece) => (piece.id === id ? { ...piece, text } : piece)) }) as Doc;

/** Un servidor de mentira que se comporta como el de verdad con las versiones. */
function fakeServer() {
  let report = first;
  const patches: ReportPatch[] = [];
  const apply = (blocks: ReportDetailOut["blocks"]) => {
    report = { ...report, version: report.version + 1, blocks };
    return report;
  };
  return {
    patches,
    clashes: 0,
    now: () => report,
    apply,
    patch: vi.fn(async (body: ReportPatch) => {
      if (body.version !== report.version) throw new ApiError("Cambiado", 409, "version");
      patches.push(body);
      return apply((body.blocks ?? report.blocks) as ReportDetailOut["blocks"]);
    }),
  };
}

function setup() {
  const server = fakeServer();
  const seen: number[] = [];
  const clash = vi.fn();
  const editing = createEditing(first, {
    patch: server.patch,
    load: async () => server.now(),
    onReport: (report) => seen.push(report.version),
    onClash: clash,
  });
  return { server, editing, seen, clash };
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe("guardado automático", () => {
  it("espera a que se deje de escribir y guarda una vez", async () => {
    const { server, editing, seen } = setup();
    for (const text of ["Hola a", "Hola a t", "Hola a todos"]) editing.change(write("t1", text));
    expect(editing.get().state).toBe("pending");
    expect(server.patches).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(1000);
    expect(server.patches).toHaveLength(1);
    expect(editing.get().state).toBe("saved");
    expect(seen).toEqual([2]);
  });

  it("volver a lo que había no guarda nada", async () => {
    const { server, editing } = setup();
    editing.change(write("t1", "Hol"));
    editing.change(write("t1", "Hola"));
    expect(editing.get().state).toBe("saved");
    await vi.advanceTimersByTimeAsync(2000);
    expect(server.patches).toHaveLength(0);
  });

  it("junta lo que otra persona ha guardado en medio", async () => {
    const { server, editing, clash } = setup();
    server.apply([
      { type: "text", id: "t1", text: "Hola" },
      { type: "text", id: "t2", text: "Hasta luego" },
    ]);
    editing.change(write("t1", "Buenas"));
    await vi.advanceTimersByTimeAsync(1000);
    expect(server.patch).toHaveBeenCalledTimes(2);
    expect(server.now().blocks).toMatchObject([{ text: "Buenas" }, { text: "Hasta luego" }]);
    expect(clash).not.toHaveBeenCalled();
    expect(editing.get().state).toBe("saved");
  });

  it("sin red lo dice, y al volver guarda", async () => {
    const { server, editing } = setup();
    server.patch.mockRejectedValueOnce(new ApiError("Sin conexión", 0, "offline"));
    editing.change(write("t1", "Buenas"));
    await vi.advanceTimersByTimeAsync(1000);
    expect(editing.get().state).toBe("offline");
    await editing.flush();
    expect(editing.get().state).toBe("saved");
    expect(server.now().blocks[0]).toMatchObject({ text: "Buenas" });
  });

  it("una orden espera a que esté todo guardado", async () => {
    const { server, editing } = setup();
    editing.change(write("t1", "Buenas"));
    const done = editing.order(async (version) => {
      expect(version).toBe(2);
      return server.apply([...server.now().blocks, { type: "heading", id: "h1", text: "Fin" }]);
    });
    await vi.runAllTimersAsync();
    await done;
    expect(editing.get().doc.pieces.map((piece) => piece.id)).toEqual(["t1", "t2", "h1"]);
  });

  it("no retrocede si llega tarde una versión vieja", async () => {
    const { editing } = setup();
    editing.change(write("t1", "Buenas"));
    await vi.advanceTimersByTimeAsync(1000);
    await editing.receive(first);
    expect(editing.get().doc.pieces[0]).toMatchObject({ text: "Buenas" });
  });
});

describe("lo que queda a medias", () => {
  it("no está en orden mientras falte guardar o se pueda deshacer algo quitado", async () => {
    const { server, editing } = setup();
    expect(editing.isSettled()).toBe(true);

    server.patch.mockRejectedValueOnce(new ApiError("Sin conexión", 0, "offline"));
    editing.change(write("t1", "Escrito en el tren"));
    await expect(editing.flush()).rejects.toThrow("Sin conexión");
    expect(editing.get().state).toBe("offline");
    expect(editing.isSettled()).toBe(false);
    await editing.flush();
    expect(server.now().blocks[0]).toMatchObject({ text: "Escrito en el tren" });
    expect(editing.isSettled()).toBe(true);

    const mark = (isGone: boolean) => (doc: Doc) =>
      ({
        ...doc,
        pieces: doc.pieces.map((piece) => (piece.id === "t2" ? { ...piece, isGone } : piece)),
      }) as Doc;
    editing.change(mark(true));
    expect(editing.get().state).toBe("saved");
    expect(editing.isSettled()).toBe(false);
    editing.change(mark(false));
    expect(editing.isSettled()).toBe(true);
  });
});
