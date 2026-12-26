import { stat } from "node:fs/promises";
import { CLIENT, DEMO, expect, open, pick, stranger, test } from "./base";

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

test("los bloques se cambian de sitio arrastrando, y Escape los deja como estaban", async ({ page }) => {
  await open(page, "/reports?new=1");
  await page.getByLabel("Proyecto", { exact: true }).selectOption({ label: "Portal de clientes" });
  await page.getByRole("button", { name: "Crear borrador" }).click();
  await expect(page.getByLabel("Título del informe")).toBeVisible();
  const blocks = page.locator("[data-item]");
  const order = () => blocks.evaluateAll((all) => all.map((one) => (one as HTMLElement).dataset.item));
  const before = await order();
  const middleOf = async (index: number) => {
    const box = await blocks.nth(index).boundingBox();
    if (!box) throw new Error("el bloque no se ve");
    return box.y + box.height / 2;
  };

  /** Baja el primer bloque hasta el tercer puesto. Con cada cambio, lo que hay debajo es otro. */
  const drag = async () => {
    await blocks.first().scrollIntoViewIfNeeded();
    await blocks.first().hover();
    const handle = await blocks
      .first()
      .getByLabel(/^Mover/)
      .boundingBox();
    if (!handle) throw new Error("el asa no se ve");
    const x = handle.x + handle.width / 2;
    await page.mouse.move(x, handle.y + handle.height / 2);
    await page.mouse.down();
    for (const place of [1, 2]) {
      await page.mouse.move(x, await middleOf(place), { steps: 5 });
      await expect.poll(async () => (await order()).indexOf(before[0])).toBe(place);
    }
  };
  await drag();
  await page.keyboard.press("Escape");
  await page.mouse.up();
  expect(await order()).toEqual(before);

  await drag();
  const saved = page.waitForResponse((response) => response.request().method() === "PATCH");
  await page.mouse.up();
  expect((await saved).ok()).toBe(true);
  await page.reload();
  // Al abrir se enseña un instante la copia del dispositivo, y después lo que diga el servidor.
  await expect.poll(async () => (await order()).slice(0, 3)).toEqual([before[1], before[2], before[0]]);
});

test("a un proyecto archivado se le hace su informe de cierre", async ({ page }) => {
  await open(page, "/");
  const name = `Traslado ${test.info().project.name} ${test.info().retry + 1}`;
  const created = await page.request.post("/api/v1/projects", { data: { name }, headers: CLIENT });
  const { id } = (await created.json()) as { id: string };
  await open(page, `/projects/${id}`);
  await pick(page, "Opciones del proyecto", "Archivar");
  await page.getByRole("dialog").getByRole("button", { name: "Archivar" }).click();
  await expect(page.getByText("Está archivado: no cuenta en la cartera ni genera avisos.")).toBeVisible();

  await page.getByRole("link", { name: "Informe", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("Proyecto", { exact: true })).toHaveValue(id);
  await dialog.getByRole("button", { name: "Crear borrador" }).click();
  await expect(page).toHaveURL(/\/reports\/[0-9a-f-]{36}/);
  await expect(page.getByLabel("Título del informe")).toBeVisible();
});
