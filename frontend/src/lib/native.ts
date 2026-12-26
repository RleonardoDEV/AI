// Lo que en la aplicación de escritorio y móvil se le pide al sistema y no al navegador.
import { dirname, downloadDir, homeDir, join } from "@tauri-apps/api/path";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { save } from "@tauri-apps/plugin-dialog";
import { writeFile } from "@tauri-apps/plugin-fs";

/**
 * La carpeta que se propone: «Descargas» y, después, la última que se haya elegido. Si no se
 * dijera ninguna, el AppImage de Linux propondría la suya, en la que no se puede escribir.
 */
let folder: string | null = null;

async function proposed(name: string): Promise<string> {
  folder ??= await downloadDir()
    .catch(homeDir)
    .catch(() => null);
  return folder ? join(folder, name) : name;
}

/** Pregunta dónde guardar el fichero. Si se cancela no pasa nada: no es un error. */
export async function saveFile(blob: Blob, name: string): Promise<void> {
  const extension = name.split(".").at(-1) ?? "";
  const path = await save({
    defaultPath: await proposed(name),
    filters: [{ name: extension.toUpperCase(), extensions: [extension] }],
  });
  if (!path) return;
  await writeFile(path, new Uint8Array(await blob.arrayBuffer()));
  // En Android no es una carpeta, sino una dirección que da el sistema.
  if (!path.includes("://")) folder = await dirname(path);
}

export async function setBadge(count: number): Promise<void> {
  // Hay escritorios que no lo tienen: el número sigue estando dentro de la aplicación.
  await getCurrentWindow()
    .setBadgeCount(count || undefined)
    .catch(() => undefined);
}
