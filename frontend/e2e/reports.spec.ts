import { stat } from "node:fs/promises";
import { DEMO, expect, open, stranger, test } from "./base";

test.use({ storageState: DEMO });

test("un informe se escribe, se descarga en cinco formatos y se comparte", async ({ page, browser }) => {
  test.slow();
  await open(page, "/reports?new=1");
  await page.getByLabel("Proyecto", { exact: true }).selectOption({ label: "App de reservas" });
  await page.getByLabel(/^Título/).fill("Informe de prueba");
  await page.getByRole("button", { name: "Crear borrador" }).click();
  await expect(page).toHaveURL(/\/reports\/[0-9a-f-]{36}/);
  await page.getByLabel("Título del informe").fill("Informe de prueba retocado");
  await expect(page.getByText("Guardado", { exact: true })).toBeVisible();

  for (const [name, extension] of [
    ["PDF", "pdf"],
    ["PowerPoint", "pptx"],
    ["Word", "docx"],
    ["Excel", "xlsx"],
    ["Página web", "html"],
  ] as const) {
    await page.getByRole("button", { name: "Descargar", exact: true }).click();
    const file = page.waitForEvent("download");
    await page.locator(".menu:visible button", { hasText: name }).click();
    const download = await file;
    expect(download.suggestedFilename()).toMatch(new RegExp(`\\.${extension}$`));
    expect((await stat(await download.path())).size).toBeGreaterThan(5_000);
  }

  await page.getByRole("button", { name: "Compartir" }).click();
  await page.getByRole("button", { name: "Crear enlace" }).click();
  const link = await page.getByRole("textbox", { name: "Enlace" }).inputValue();
  // Quien recibe el enlace no tiene cuenta.
  const guest = await stranger(browser);
  await guest.goto(link);
  await expect(guest.getByRole("heading", { level: 1 })).toContainText("Informe de prueba retocado");
  expect((await guest.request.get("/api/v1/reports")).status()).toBe(401);
});
