import { screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { addDays, today } from "@/lib/dates";
import { SessionGate } from "@/session";
import { CONFIG, ME, serve, show } from "@/testing/app";
import { Component } from "./people";

const ANA = {
  id: "u1",
  email: "ada@example.com",
  name: "Ada Ruiz",
  role: "ADMIN",
  is_active: true,
  is_pending: false,
  last_login_at: null,
};

function open(auth: "local" | "entra", expires: string | null) {
  const calls = serve({
    "GET /auth/me": [200, ME],
    "GET /config": [200, { ...CONFIG, auth }],
    "GET /users": [200, [ANA]],
    "GET /workspace/sign-in": [200, { provider: auth, certificate_expires: expires }],
  });
  show(
    <SessionGate entry={null}>
      <Component />
    </SessionGate>,
  );
  return calls;
}

it("con Microsoft dice hasta cuándo vale el certificado", async () => {
  open("entra", addDays(today(), 200));
  await screen.findByRole("img", { name: "En orden:" });
});

it("avisa si queda un mes o menos", async () => {
  open("entra", addDays(today(), 30));
  await screen.findByRole("img", { name: "Caduca pronto:" });
});

it("cuenta qué pasa cuando ya ha caducado", async () => {
  open("entra", addDays(today(), -1));
  await screen.findByText(/nadie puede volver a entrar/);
});

it("con secreto en vez de certificado no hay nada que decir", async () => {
  const calls = open("entra", null);
  await expect.poll(() => calls.some((call) => call.route === "GET /workspace/sign-in")).toBe(true);
  expect(screen.queryByText("Entrar con Microsoft")).toBeNull();
});

it("con cuentas propias ni se pregunta", async () => {
  const calls = open("local", null);
  await screen.findByRole("region", { name: "Personas del espacio" });
  expect(calls.some((call) => call.route === "GET /workspace/sign-in")).toBe(false);
});
