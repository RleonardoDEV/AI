import { CLIENT, DEMO, expect, test as setup } from "./base";

// Una sola visita a la demostración para todas las pruebas: crear sus datos cuesta un par de segundos.
setup("entrar en la demostración", async ({ page, baseURL }) => {
  const response = await page.request.post("/api/v1/auth/demo", {
    data: { client: "web" },
    headers: { ...CLIENT, Origin: baseURL ?? "" },
  });
  expect(response.status()).toBe(201);
  await page.context().storageState({ path: DEMO });
});
