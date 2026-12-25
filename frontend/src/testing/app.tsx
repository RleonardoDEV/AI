import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { vi } from "vitest";
import type { AppConfigOut, MeOut } from "@/api/schema";

export const CONFIG: AppConfigOut = {
  app_name: "Atalaya",
  version: "1.0.0",
  auth: "local",
  needs_setup: false,
  needs_setup_code: false,
  demo_enabled: false,
  ai_engine: "local",
  ai_is_external: false,
};

export const ME: MeOut = {
  id: "u1",
  email: "ada@example.com",
  name: "Ada Ruiz",
  role: "ADMIN",
  can_write: true,
  is_admin: true,
  has_password: true,
  preferences: {},
  workspace: {
    id: "w1",
    name: "Acme",
    is_demo: false,
    currency: "EUR",
    allow_sharing: true,
    holidays: [],
    tolerance_workdays: 0,
  },
};

export type Answer = [status: number, body: unknown];

/** Un servidor de mentira: «GET /config» → lo que contesta. Lo demás, 404. */
export function serve(answers: Record<string, Answer | ((body: unknown) => Answer)>) {
  const calls: { route: string; body: unknown }[] = [];
  const fetch = vi.fn(async (input: string, init: RequestInit = {}) => {
    const path = new URL(input, "http://localhost").pathname.replace("/api/v1", "");
    const route = `${init.method ?? "GET"} ${path}`;
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ route, body });
    const found = answers[route] ?? [404, { detail: "No existe.", code: "not_found" }];
    const [status, value] = typeof found === "function" ? found(body) : found;
    return new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  return calls;
}

/** Dibuja una pantalla con lo que la rodea en la aplicación: las consultas y las rutas. */
export function show(element: ReactElement, { path = "/", at = path }: { path?: string; at?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path, element }], { initialEntries: [at] });
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { ...view, client, router };
}

/** Abre un menú y da sus órdenes. Aquí no hay capas: se le avisa como haría el navegador al pulsar. */
export function openMenu(name: string) {
  const trigger = screen.getByRole("button", { name });
  const layer = document.getElementById(trigger.getAttribute("commandfor") ?? "") as HTMLElement;
  fireEvent(layer, Object.assign(new Event("beforetoggle"), { newState: "open" }));
  // La hoja de estilos de jsdom lo sigue teniendo por cerrado.
  const items = within(layer).getAllByRole("menuitem", { hidden: true });
  return new Map(items.map((item) => [item.textContent, item]));
}
