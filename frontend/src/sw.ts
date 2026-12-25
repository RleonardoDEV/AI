// Para que la aplicación abra al instante y también sin conexión.
//
// Aquí solo se guarda la propia aplicación: el HTML, el código, la letra y los iconos. Los
// datos no pasan por este fichero: los guarda `api/cache.ts`, que sabe de quién son y los
// borra al cerrar la sesión.

declare const self: ServiceWorkerGlobalScope;
/** Los rellena `vite.config.ts` al compilar, con los ficheros de esta versión. */
declare const __FILES__: readonly string[];
declare const __BUILD__: string;

const PREFIX = "atalaya-app-";
const CACHE = PREFIX + __BUILD__;
const FILES = new Set(__FILES__);
/** Lo que siempre contesta el servidor: la API, los informes compartidos y el conector MCP. */
const SERVER = /^\/(api|s|mcp)(\/|$)/;

async function install(): Promise<void> {
  const cache = await caches.open(CACHE);
  await Promise.all(
    [...FILES].map(async (url) => {
      // Con huella en el nombre, el contenido no cambia: si ya se tenía, no se vuelve a bajar.
      const known = url.startsWith("/assets/") ? await caches.match(url) : undefined;
      const response = known ?? (await fetch(url, { cache: "reload" }));
      if (!response.ok) throw new Error(`${url}: ${response.status}`);
      await cache.put(url, response);
    }),
  );
}

async function activate(): Promise<void> {
  // La versión anterior se conserva: puede haber otra pestaña abierta que todavía la use.
  const old = (await caches.keys()).filter((name) => name.startsWith(PREFIX) && name !== CACHE);
  await Promise.all(old.slice(0, -1).map((name) => caches.delete(name)));
  await self.clients.claim();
}

/** Cualquier pantalla es el mismo documento; la ruta la interpreta la aplicación. */
async function page(request: Request): Promise<Response> {
  const cache = await caches.open(CACHE);
  return (await cache.match("/")) ?? fetch(request);
}

async function file(request: Request): Promise<Response> {
  return (await caches.match(request, { ignoreVary: true })) ?? fetch(request);
}

self.addEventListener("install", (event) => event.waitUntil(install()));
self.addEventListener("activate", (event) => event.waitUntil(activate()));

self.addEventListener("message", (event) => {
  // Lo pide la persona al pulsar «Actualizar»: nunca se cambia la versión a mitad de algo.
  if (event.data === "update") void self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (request.method !== "GET" || origin !== self.location.origin || SERVER.test(pathname)) return;
  if (request.mode === "navigate") event.respondWith(page(request));
  else if (FILES.has(pathname) || pathname.startsWith("/assets/")) event.respondWith(file(request));
});

export {};
