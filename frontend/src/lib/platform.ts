// Dónde se está ejecutando la aplicación: en un navegador, servida por la propia API, o
// dentro de la aplicación de escritorio o móvil, que se conecta al servidor que se le diga.

export const isNative = "__TAURI_INTERNALS__" in globalThis;
export const isApple = /Mac|iPhone|iPad/.test(globalThis.navigator?.platform ?? "");

const SERVER = "atalaya.server";
const TOKEN = "atalaya.token";

/** Dirección del servidor. En la web es el mismo origen, así que queda vacía. */
export function serverUrl(): string {
  return isNative ? (localStorage.getItem(SERVER) ?? "") : "";
}

export function setServerUrl(url: string): void {
  const next = url.trim().replace(/\/+$/, "");
  // La sesión de un servidor no se le enseña a otro.
  if (next !== serverUrl()) setSessionToken(null);
  localStorage.setItem(SERVER, next);
}

/** Dirección con la que se escriben los enlaces que salen de la aplicación. */
export function publicUrl(path: string): string {
  return `${serverUrl() || location.origin}${path}`;
}

/** El número que lleva el icono de la aplicación instalada, donde el sistema lo permite. */
export function showBadge(count: number): void {
  if (isNative) void import("./native").then((native) => native.setBadge(count));
  else if ("setAppBadge" in navigator) void navigator.setAppBadge(count).catch(() => undefined);
}

/** En la web manda la cookie de sesión, que este código no puede leer. */
export function sessionToken(): string | null {
  return isNative ? localStorage.getItem(TOKEN) : null;
}

export function setSessionToken(token: string | null): void {
  if (!isNative) return;
  if (token) localStorage.setItem(TOKEN, token);
  else localStorage.removeItem(TOKEN);
}
