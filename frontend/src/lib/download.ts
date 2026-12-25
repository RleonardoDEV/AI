// Guardar en el dispositivo un fichero que viene de la API.
import { type RawOptions, send } from "@/api/client";
import { isNative } from "./platform";

/** El nombre que propone el servidor, con sus tildes si las trae. */
function nameOf(response: Response, fallback: string): string {
  const header = response.headers.get("content-disposition") ?? "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)?.[1];
  if (encoded) return decodeURIComponent(encoded);
  return /filename="([^"]+)"/i.exec(header)?.[1] ?? fallback;
}

export async function saveBlob(blob: Blob, name: string): Promise<void> {
  if (isNative) return (await import("./native")).saveFile(blob, name);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  // El navegador necesita un momento para empezar a leerlo.
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

export async function download(route: string, options: RawOptions, fallback: string): Promise<void> {
  const response = await send("get", route, options);
  await saveBlob(await response.blob(), nameOf(response, fallback));
}
