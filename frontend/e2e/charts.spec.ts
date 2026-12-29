import { readFile } from "node:fs/promises";
import { CLIENT, DEMO, expect, open, pick, projectPath, test } from "./base";

test.use({ storageState: DEMO });

test("un gráfico se lee con el teclado, como tabla y como datos", async ({ page }) => {
  await open(page, await projectPath(page, "ERP", "/finance"));
  const figure = page
    .getByRole("figure")
    .filter({ has: page.locator("svg[data-plot]") })
    .first();
  const title = (await figure.getByRole("heading").first().innerText()).trim();

  const named = page.getByRole("figure", { name: title });
  const reader = named.getByRole("slider");
  await reader.focus();
  const before = await reader.getAttribute("aria-valuetext");
  await page.keyboard.press("End");
  await expect(reader).not.toHaveAttribute("aria-valuetext", before ?? "");

  const file = page.waitForEvent("download");
  await pick(page, `Opciones de «${title}»`, "Descargar datos (CSV)");
  const text = await readFile(await (await file).path(), "utf8");
  expect(text.startsWith("\ufeff")).toBe(true);
  expect(text.split("\r\n").length).toBeGreaterThan(2);

  await pick(page, `Opciones de «${title}»`, "Ver como tabla");
  const table = named.getByRole("table");
  // Las mismas filas que en el fichero, con su cabecera.
  await expect(table.getByRole("row")).toHaveCount(text.split("\r\n").length);
});

test("la imagen de un gráfico se descarga con su contenido", async ({ page }) => {
  await open(page, await projectPath(page, "ERP", "/finance"));
  const figure = page
    .getByRole("figure")
    .filter({ has: page.locator("svg[data-plot]") })
    .first();
  const title = (await figure.getByRole("heading").first().innerText()).trim();
  const file = page.waitForEvent("download");
  await pick(page, `Opciones de «${title}»`, "Descargar imagen");
  const image = await readFile(await (await file).path());
  expect(image.subarray(1, 4).toString()).toBe("PNG");
  expect(image.length).toBeGreaterThan(10_000);
});

test("un panel nuevo, con su gráfico", async ({ page }) => {
  await open(page, "/dashboards");
  await page.getByRole("button", { name: "Nuevo panel" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(/^Nombre/).fill("Panel de prueba");
  await dialog.getByRole("button", { name: /^Crear/ }).click();
  await expect(page).toHaveURL(/\/dashboards\/[0-9a-f-]{36}/);
  await expect(page.getByRole("heading", { level: 1, name: "Panel de prueba" })).toBeVisible();
});

test("una lista larga en un panel se desplaza por dentro y no estira el gráfico de al lado", async ({
  page,
}) => {
  const library = await (await page.request.get("/api/v1/charts/library")).json();
  const spec = (type: string) =>
    library.find((one: { spec: { type: string } }) => one.spec.type === type).spec;
  const widget = (id: string, spec: object) => ({ id, kind: "chart", width: 2, spec });
  const made = await page.request.post("/api/v1/dashboards", {
    headers: CLIENT,
    data: {
      name: "Lista larga",
      description: "",
      is_shared: false,
      widgets: [
        widget("lista", { ...spec("list"), filters: [], limit: 100 }),
        widget("barras", { ...spec("bar"), title: "Al lado" }),
      ],
    },
  });
  expect(made.ok()).toBe(true);
  await open(page, `/dashboards/${(await made.json()).id}`);

  const list = page.getByRole("region").filter({ has: page.getByRole("table") });
  await expect(list.getByRole("row")).toHaveCount(101);
  const beside = await page.getByRole("figure", { name: "Al lado" }).boundingBox();
  expect(beside?.height).toBeLessThan(700);

  // Con el teclado baja la lista, no la página, y la cabecera sigue a la vista.
  const head = list.getByRole("columnheader").first();
  const top = (await head.boundingBox())?.y;
  await list.focus();
  await page.keyboard.press("PageDown");
  await expect.poll(() => list.evaluate((one) => one.scrollTop)).toBeGreaterThan(100);
  expect((await head.boundingBox())?.y).toBe(top);
  expect(await page.evaluate(() => scrollY)).toBe(0);
});

test("un enlace filtrado por un proyecto que ya no está lo dice, y deja ver los demás", async ({ page }) => {
  await open(page, "/dashboards");
  const panel = await page.locator("main a[href^='/dashboards/']").first().getAttribute("href");
  for (const path of [panel, "/kpis", "/goals", "/reports", "/routines", "/alerts"]) {
    await open(page, `${path}?project=11111111-1111-4111-8111-111111111111`);
    await expect(page.getByText("Esto no está disponible")).toBeVisible();
    await page.getByRole("button", { name: "Ver todos los proyectos" }).click();
    await expect(page.getByText("Esto no está disponible")).toHaveCount(0);
    expect(new URL(page.url()).search).toBe("");
  }
});
