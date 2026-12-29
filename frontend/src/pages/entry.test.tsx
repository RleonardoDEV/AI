import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { q } from "@/api/queries";
import { CONFIG, ME, serve, show } from "@/testing/app";
import { Entry } from "./entry";

const REFUSED: [number, unknown] = [
  401,
  { detail: "El correo o la contraseña no son correctos.", code: "auth" },
];

describe("entrar con cuenta propia", () => {
  it("dice lo que contesta el servidor y deja corregirlo; al acertar, guarda quién es", async () => {
    let tries = 0;
    const calls = serve({
      "GET /config": [200, CONFIG],
      "POST /auth/login": () => (tries++ === 0 ? REFUSED : [200, { me: ME, token: null }]),
    });
    const user = userEvent.setup();
    const { client } = show(<Entry />);
    await user.type(await screen.findByLabelText("Correo"), "ada@example.com");
    await user.type(screen.getByLabelText("Contraseña"), "una frase larga{Enter}");
    expect(await screen.findByText("El correo o la contraseña no son correctos.")).toBeTruthy();
    expect(client.getQueryData(q.me().queryKey)).toBeUndefined();

    await user.click(screen.getByRole("button", { name: "Entrar" }));
    await waitFor(() => expect(client.getQueryData(q.me().queryKey)).toEqual(ME));
    expect(calls.at(-1)?.route === "GET /config" ? calls.at(-2) : calls.at(-1)).toEqual({
      route: "POST /auth/login",
      body: { client: "web", email: "ada@example.com", password: "una frase larga" },
    });
  });

  it("en una instalación nueva pide crear el espacio, y el código que ha escrito el servidor", async () => {
    const calls = serve({
      "GET /config": [200, { ...CONFIG, needs_setup: true, needs_setup_code: true }],
      "POST /auth/setup": [201, { me: ME, token: null }],
    });
    const user = userEvent.setup();
    show(<Entry />);
    await screen.findByRole("heading", { name: "Crear tu espacio de trabajo" });
    await user.type(screen.getByLabelText("Código de instalación"), "abc");
    await user.type(screen.getByLabelText("Nombre de la organización o del equipo"), "Acme");
    await user.type(screen.getByLabelText("Tu nombre"), "Ada");
    await user.type(screen.getByLabelText("Correo"), "ada@example.com");
    await user.type(screen.getByLabelText("Contraseña"), "una frase larga{Enter}");
    await waitFor(() =>
      expect(calls.find((call) => call.route === "POST /auth/setup")?.body).toEqual({
        client: "web",
        setup_code: "abc",
        workspace: "Acme",
        name: "Ada",
        email: "ada@example.com",
        password: "una frase larga",
      }),
    );
  });

  it("con un código que ya no vale, lo explica", async () => {
    serve({
      "GET /config": [200, CONFIG],
      "POST /auth/device-code/redeem": [401, { detail: "El código ha caducado.", code: "auth" }],
    });
    const user = userEvent.setup();
    show(<Entry />);
    await user.click(await screen.findByRole("button", { name: "Entra con un código" }));
    const code = screen.getByLabelText("Código");
    expect(document.activeElement).toBe(code);
    await user.type(code, "abcd-efgh{Enter}");
    expect(await screen.findByText("El código ha caducado.")).toBeTruthy();
  });
});

describe("decir dónde está el servidor", () => {
  it("en Android explica que hace falta HTTPS, y no lo achaca a la red", async () => {
    vi.stubGlobal("__TAURI_INTERNALS__", {});
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Linux; Android 16) Mobile");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    vi.resetModules();
    const native = await import("./entry");
    const user = userEvent.setup();
    show(<native.Entry />);
    const server = await screen.findByLabelText("Dirección del servidor");
    await user.type(server, "http://192.168.1.20:8000{Enter}");
    expect(await screen.findByText("En Android, la dirección tiene que empezar por https://.")).toBeTruthy();

    await user.clear(server);
    await user.type(server, "proyectos.empresa.com{Enter}");
    expect(await screen.findByText("No hay conexión con el servidor.")).toBeTruthy();
    expect(fetch).toHaveBeenLastCalledWith("https://proyectos.empresa.com/api/v1/config", expect.anything());
  });

  it("si nadie contesta a tiempo, deja de esperar y lo dice", async () => {
    vi.stubGlobal("__TAURI_INTERNALS__", {});
    const late = AbortSignal.abort(new DOMException("", "TimeoutError"));
    vi.spyOn(AbortSignal, "timeout").mockReturnValue(late);
    vi.stubGlobal(
      "fetch",
      vi.fn((_: string, init: RequestInit) => Promise.reject(init.signal?.reason)),
    );
    vi.resetModules();
    const native = await import("./entry");
    const user = userEvent.setup();
    show(<native.Entry />);
    await user.type(await screen.findByLabelText("Dirección del servidor"), "10.0.0.9:8000{Enter}");
    expect(await screen.findByText("No hay conexión con el servidor.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Conectar" })).toBeTruthy();
  });
});

describe("entrar con Microsoft", () => {
  it("no hay contraseña que escribir", async () => {
    serve({ "GET /config": [200, { ...CONFIG, auth: "entra" }] });
    show(<Entry />);
    expect(await screen.findByRole("button", { name: "Iniciar sesión con Microsoft" })).toBeTruthy();
    expect(screen.queryByLabelText("Contraseña")).toBeNull();
  });

  it("explica por qué se ha vuelto sin entrar, y lo quita de la dirección", async () => {
    history.replaceState(null, "", "/plan?signin=cancelled&view=board");
    vi.resetModules();
    const { signInProblem } = await import("@/lib/signin");
    expect(signInProblem()).toBe("Has cancelado el inicio de sesión de Microsoft.");
    expect(`${location.pathname}${location.search}`).toBe("/plan?view=board");
  });
});
