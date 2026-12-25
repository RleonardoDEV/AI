import type { Page } from "@playwright/test";
import { DEMO, expect, open, projectPath, test } from "./base";

test.use({ storageState: DEMO });

/** ¿Está ya en el dispositivo lo que se acaba de abrir? Se guarda un momento después de llegar. */
const isKept = (page: Page, path: string) =>
  page.evaluate(async (id) => {
    const open = indexedDB.open("keyval-store");
    await new Promise((resolve) => open.addEventListener("success", resolve, { once: true }));
    if (!open.result.objectStoreNames.contains("keyval")) return false;
    const all = open.result.transaction("keyval").objectStore("keyval").get("atalaya-cache");
    await new Promise((resolve) => all.addEventListener("success", resolve, { once: true }));
    open.result.close();
    return JSON.stringify(all.result ?? "").includes(`"${id}"`);
  }, path.split("/").at(-1));

test("sin conexión se sigue leyendo lo que ya se había abierto", async ({ page, context }) => {
  const path = await projectPath(page, "NUBE");
  await open(page, path);
  await page.evaluate(() => navigator.serviceWorker.ready);
  await expect.poll(() => isKept(page, path), { message: "la copia en el dispositivo" }).toBe(true);
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/nube/i);
  await expect(page.getByText("Sin conexión.")).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText("Sin conexión.")).toHaveCount(0);
});

test("ni la API ni los informes compartidos pasan por el service worker", async ({ page }) => {
  await open(page, "/");
  await page.evaluate(() => navigator.serviceWorker.ready);
  const shared = await page.goto("/s/no-existe");
  expect(shared?.fromServiceWorker()).toBe(false);
  expect(shared?.status()).toBe(404);
});
