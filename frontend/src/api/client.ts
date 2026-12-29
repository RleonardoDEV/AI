// Cliente de la API. Las rutas, los parámetros y las respuestas salen del contrato que
// publica el backend (`schema.d.ts`): una ruta mal escrita o un campo que ya no existe no
// compila.
import { isNative, serverUrl, sessionToken } from "@/lib/platform";
import { createStore } from "@/lib/store";
import type { paths } from "./schema";

const PREFIX = "/api/v1";
type Verb = "get" | "post" | "put" | "patch" | "delete";
type Route = { [K in keyof paths]: K extends `${typeof PREFIX}${infer R}` ? R : never }[keyof paths];
type Operation<R extends Route, V extends Verb> = NonNullable<paths[`${typeof PREFIX}${R}` & keyof paths][V]>;
type Routes<V extends Verb> = { [R in Route]: [Operation<R, V>] extends [never] ? never : R }[Route];

type Json<T> = T extends { content: { "application/json": infer B } } ? B : never;
type Ok<T> = T extends { responses: infer S } ? Json<S[keyof S & (200 | 201)]> : never;
type Part<T, K extends "path" | "query"> = T extends { parameters: { [P in K]?: infer Q } } ? Q : never;
type Body<T> = T extends { requestBody: { content: { "application/json": infer B } } }
  ? { body: B }
  : T extends { requestBody: { content: { "multipart/form-data": unknown } } }
    ? { body: FormData }
    : { body?: undefined };
type Path<T> = [Part<T, "path">] extends [undefined | never]
  ? { path?: undefined }
  : { path: NonNullable<Part<T, "path">> };
type Options<T> = Path<T> & Body<T> & { query?: Part<T, "query">; signal?: AbortSignal };
type Arguments<T> =
  Record<string, never> extends Path<T> & Body<T> ? [options?: Options<T>] : [options: Options<T>];

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }

  /** Sin respuesta del servidor: no hay red o está parado. */
  get isOffline(): boolean {
    return this.status === 0;
  }
}

/** Si el servidor contesta. Lo dice cada petición, también la conexión de avisos en directo. */
export const isReachable = createStore(true);
const reached = (value: boolean) => {
  if (isReachable.get() !== value) isReachable.set(value);
};

/** Quien necesite enterarse de que la sesión ha dejado de valer se apunta aquí. */
export const sessionEnded = new EventTarget();

export function apiUrl(route: string, path?: object, query?: object): string {
  const filled = route.replace(/\{(\w+)\}/g, (_, name: string) =>
    encodeURIComponent(String((path as Record<string, unknown> | undefined)?.[name] ?? "")),
  );
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") search.set(name, String(value));
  }
  const tail = search.size ? `?${search}` : "";
  return `${serverUrl()}${PREFIX}${filled}${tail}`;
}

export interface RawOptions {
  path?: object | undefined;
  query?: object | undefined;
  body?: unknown;
  signal?: AbortSignal | undefined;
}

/** Hace la petición y devuelve la respuesta sin leer; lanza `ApiError` si no ha ido bien. */
export async function send(verb: string, route: string, options: RawOptions = {}): Promise<Response> {
  const { path, query, body, signal } = options;
  const headers: Record<string, string> = { "X-Atalaya-Client": isNative ? "native" : "web" };
  const token = sessionToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined && !(body instanceof FormData)) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(apiUrl(route, path, query), {
      method: verb.toUpperCase(),
      headers,
      credentials: isNative ? "omit" : "same-origin",
      ...(body === undefined ? {} : { body: body instanceof FormData ? body : JSON.stringify(body) }),
      ...(signal ? { signal } : {}),
    });
  } catch (error) {
    // Quien la cancela ya lo sabe. Si lo que se ha acabado es el plazo, el servidor no contesta.
    if (signal?.aborted && signal.reason?.name !== "TimeoutError") throw error;
    reached(false);
    throw new ApiError("No hay conexión con el servidor.", 0, "offline");
  }
  // El 502 y el 504 los da el servidor de delante cuando la aplicación no está.
  reached(response.status !== 502 && response.status !== 504);
  if (response.ok) return response;

  const problem = await readProblem(response);
  if (response.status === 401 && !route.startsWith("/auth/")) sessionEnded.dispatchEvent(new Event("end"));
  throw problem;
}

async function readProblem(response: Response): Promise<ApiError> {
  const data = (await response.json().catch(() => null)) as { detail?: unknown; code?: unknown } | null;
  const detail =
    typeof data?.detail === "string"
      ? data.detail
      : response.status >= 502
        ? "El servidor no responde. Inténtalo dentro de un momento."
        : "Algo ha fallado en el servidor. Inténtalo otra vez.";
  return new ApiError(detail, response.status, typeof data?.code === "string" ? data.code : "error");
}

function verb<V extends Verb>(name: V) {
  return async <R extends Routes<V>>(
    route: R,
    ...args: Arguments<Operation<R, V>>
  ): Promise<Ok<Operation<R, V>>> => {
    const response = await send(name, route, args[0] as RawOptions | undefined);
    return (await response.json()) as Ok<Operation<R, V>>;
  };
}

export const api = {
  get: verb("get"),
  post: verb("post"),
  put: verb("put"),
  patch: verb("patch"),
  delete: verb("delete"),
};

/** Texto que se enseña cuando algo falla, venga de donde venga el error. */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Algo ha fallado. Inténtalo otra vez.";
}
