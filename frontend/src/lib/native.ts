// Lo que en la aplicación de escritorio y móvil se le pide al sistema y no al navegador.
import { getCurrentWindow } from "@tauri-apps/api/window";
import { save } from "@tauri-apps/plugin-dialog";
import { writeFile } from "@tauri-apps/plugin-fs";

/** Pregunta dónde guardar el fichero. Si se cancela no pasa nada: no es un error. */
export async function saveFile(blob: Blob, name: string): Promise<void> {
  const extension = name.split(".").at(-1) ?? "";
  const path = await save({
    defaultPath: name,
    filters: [{ name: extension.toUpperCase(), extensions: [extension] }],
  });
  if (path) await writeFile(path, new Uint8Array(await blob.arrayBuffer()));
}

export async function setBadge(count: number): Promise<void> {
  // Hay escritorios que no lo tienen: el número sigue estando dentro de la aplicación.
  await getCurrentWindow()
    .setBadgeCount(count || undefined)
    .catch(() => undefined);
}
