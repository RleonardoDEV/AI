import { DEMO, expect, open, projectPath, test } from "./base";

test.use({ storageState: DEMO });

test("una barra del cronograma se mueve arrastrando, con el teclado, y se deshace", async ({ page }) => {
  await open(page, await projectPath(page, "PORTAL", "/plan?view=gantt"));
  const chart = page.getByRole("region", { name: "Cronograma" });
  const bars = chart.locator("button[aria-label*=' – ']:not([disabled])");
  const bar = bars.last();
  await bar.scrollIntoViewIfNeeded();
  const name = (await bar.getAttribute("aria-label")) ?? "";
  const same = chart.getByRole("button", { name, exact: true });

  const drag = async (days: number, end: () => Promise<void>) => {
    const box = await bar.boundingBox();
    if (!box) throw new Error("la barra no se ve");
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + days, y, { steps: 6 });
    await end();
  };
  // Escape a mitad de arrastre lo deja donde estaba, y no abre la ficha.
  await drag(40, async () => {
    await page.keyboard.press("Escape");
    await page.mouse.up();
  });
  await expect(same).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);

  await drag(40, () => page.mouse.up());
  await expect(same).toHaveCount(0);
  await page.getByRole("button", { name: "Deshacer" }).last().click();
  await expect(same).toBeVisible();

  await same.focus();
  await page.keyboard.press("Shift+ArrowRight");
  await expect(same).toHaveCount(0);
  await page.getByRole("button", { name: "Deshacer" }).last().click();
  await expect(same).toBeVisible();
});

test("una tarea se crea, se cambia y se borra", async ({ page }) => {
  await open(page, await projectPath(page, "SEDE", "/plan?view=table"));
  // Si la prueba se repite, la tarea de la vez anterior puede seguir ahí.
  const title = `Pedir ${test.info().retry + 1} juegos de llaves`;
  await page.getByRole("button", { name: "Nueva tarea" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Qué hay que hacer").fill(title);
  await dialog.getByRole("button", { name: /^(Añadir|Crear)/ }).click();
  const row = page.getByRole("row", { name: title });
  await expect(row).toBeVisible();

  await row.getByRole("button", { name: `Estado de «${title}»` }).click();
  await page.locator(".menu:visible button", { hasText: "En curso" }).click();
  await expect(row.getByRole("button", { name: /: En curso$/ })).toBeVisible();

  await row.getByRole("button", { name: title, exact: true }).click();
  await expect(dialog.getByLabel("Título")).toHaveValue(title);
  await dialog.getByLabel("Título").fill(`${title} y el mando`);
  await page.keyboard.press("Tab");
  await dialog.getByRole("button", { name: "Cerrar" }).click();
  await expect(page.getByRole("row", { name: `${title} y el mando` })).toBeVisible();

  await page.getByRole("button", { name: `${title} y el mando`, exact: true }).click();
  await dialog
    .getByRole("button", { name: /Borrar/ })
    .first()
    .click();
  await page.getByRole("dialog").last().getByRole("button", { name: "Borrar" }).click();
  await expect(row).toHaveCount(0);
});

test("el reajuste enseña lo que cambiaría antes de tocar nada", async ({ page }) => {
  await open(page, await projectPath(page, "ERP", "/plan?view=table"));
  await page.getByRole("button", { name: "Reajustar las fechas" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("checkbox", { name: /^Mover «/ }).first()).toBeChecked();
  await dialog.getByRole("button", { name: "Cancelar" }).click();
  await expect(dialog).toHaveCount(0);
});

test("se menciona a alguien en un comentario, sin quitar las manos del teclado", async ({ page }) => {
  await open(page, await projectPath(page, "PORTAL", "/plan?view=table"));
  await page.locator("main table tbody .row-link").nth(2).click();
  const box = page.getByLabel("Escribir un comentario");
  const text = `antes del viernes, vuelta ${test.info().retry + 1}`;
  await box.click();
  await box.pressSequentially("¿Lo miras tú, @mar");
  const first = page.getByRole("listbox", { name: "Personas" }).getByRole("option").first();
  const person = (await first.innerText()).trim().split("\n").at(-1) ?? "";
  expect(person).toMatch(/^Mar/);
  await page.keyboard.press("Enter");
  await box.pressSequentially(`${text}?`);
  await page.keyboard.press("ControlOrMeta+Enter");
  const comment = page.getByRole("dialog").getByRole("listitem").filter({ hasText: text });
  await expect(comment).toContainText(person);
  await expect(box).toHaveValue("");
  // La ficha sigue abierta: Intro y Escape eran de la lista, no suyos.
  await expect(page.getByRole("dialog")).toHaveCount(1);
});
