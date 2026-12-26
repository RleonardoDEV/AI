import { beforeEach, expect, test, vi } from "vitest";

const system = vi.hoisted(() => ({
  downloads: vi.fn<() => Promise<string>>(),
  save: vi.fn<(options: { defaultPath: string }) => Promise<string | null>>(),
  write: vi.fn<(path: string, data: Uint8Array) => Promise<void>>(),
}));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: vi.fn() }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ save: system.save }));
vi.mock("@tauri-apps/plugin-fs", () => ({ writeFile: system.write }));
vi.mock("@tauri-apps/api/path", () => ({
  downloadDir: system.downloads,
  homeDir: async () => "/home/marta",
  join: async (...parts: string[]) => parts.join("/"),
  dirname: async (path: string) => path.slice(0, path.lastIndexOf("/")),
}));

const proposed = () => system.save.mock.calls.map(([options]) => options.defaultPath);
let saveFile: typeof import("./native").saveFile;

beforeEach(async () => {
  vi.resetAllMocks();
  vi.resetModules();
  system.downloads.mockResolvedValue("/home/marta/Descargas");
  ({ saveFile } = await import("./native"));
});

test("se propone Descargas y, después, la última carpeta elegida", async () => {
  system.save.mockResolvedValueOnce(null).mockResolvedValue("/home/marta/Comité/enero.pdf");
  await saveFile(new Blob(["a"]), "informe.pdf");
  expect(system.write).not.toHaveBeenCalled();
  await saveFile(new Blob(["a"]), "informe.pdf");
  await saveFile(new Blob(["a"]), "datos.csv");
  expect(proposed()).toEqual([
    "/home/marta/Descargas/informe.pdf",
    "/home/marta/Descargas/informe.pdf",
    "/home/marta/Comité/datos.csv",
  ]);
  expect(system.write).toHaveBeenCalledWith("/home/marta/Comité/enero.pdf", new Uint8Array([97]));
});

test("sin carpeta de descargas se propone la personal", async () => {
  system.downloads.mockRejectedValue(new Error("no hay"));
  system.save.mockResolvedValue("content://documentos/12");
  await saveFile(new Blob(["a"]), "informe.pdf");
  await saveFile(new Blob(["a"]), "informe.pdf");
  // Lo que devuelve Android no es una carpeta en la que seguir.
  expect(proposed()).toEqual(["/home/marta/informe.pdf", "/home/marta/informe.pdf"]);
});
