import { CLIENT, DEMO, expect, test as setup } from "./base";

// Una sola visita a la demostración para todas las pruebas: crear sus datos cuesta un par de segundos.
// Sin abrir un navegador: así vale también donde solo está el que se va a probar.
setup("entrar en la demostración", async ({ request, baseURL }) => {
  const response = await request.post("/api/v1/auth/demo", {
    data: { client: "web" },
    headers: { ...CLIENT, Origin: baseURL ?? "" },
  });
  expect(response.status()).toBe(201);
  await request.storageState({ path: DEMO });
});
