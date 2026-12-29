import { DEMO, expect, open, pick, projectPath, test } from "./base";

test.use({ storageState: DEMO });

test("el copiloto contesta con fuentes y propone cambios que solo hace si se aceptan", async ({ page }, {
  retry,
  repeatEachIndex,
}) => {
  const title = `Revisar certificados del banco ${retry + 1}.${repeatEachIndex + 1}`;
  await open(page, await projectPath(page, "ERP"));
  await page.keyboard.press("Control+j");
  const question = page.getByRole("textbox", { name: "Tu pregunta" });
  const answers = page.getByRole("log");
  await expect(question).toBeFocused();
  await question.fill("¿Cuándo terminará?");
  await page.keyboard.press("Enter");
  await expect(answers).toHaveAttribute("aria-busy", "false");
  await expect(answers.getByText(/2027/).first()).toBeVisible();

  await question.fill(`Crea la tarea «${title}» para Víctor Lasarte antes del 15 de enero`);
  await page.keyboard.press("Enter");
  const apply = page.getByRole("button", { name: /^Aplicar/ }).first();
  await expect(apply).toBeVisible();
  const tasks = async () => {
    const response = await page.request.get(`/api/v1${new URL(page.url()).pathname}/tasks`);
    return JSON.stringify(await response.json());
  };
  expect(await tasks()).not.toContain(title);
  await apply.click();
  await expect(page.getByRole("link", { name: "Ver la tarea" })).toBeVisible();
  expect(await tasks()).toContain(title);
});

test("preguntar por un gráfico explica ese, y lo que venga después sigue hablando de lo mismo", async ({
  page,
}) => {
  await open(page, "/kpis");
  await page.getByRole("button", { name: "Rendimiento de coste (CPI)" }).click();
  await pick(page, "Opciones de «Semana a semana»", "Preguntar al copiloto");
  // La ventana del KPI se cierra: la respuesta llega detrás.
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const answers = page.getByRole("log");
  await expect(answers).toHaveAttribute("aria-busy", "false");
  await expect(answers.getByText(/^Rendimiento de coste \(CPI\), semana a semana: /)).toBeVisible();
  await expect(page.getByRole("button", { name: "Preguntar sobre: Toda la cartera" })).toBeVisible();

  await open(page, await projectPath(page, "ERP", "/finance"));
  await pick(page, "Opciones de «Por categoría»", "Preguntar al copiloto");
  await expect(answers.getByText("¿En qué se está yendo el presupuesto?")).toBeVisible();
  await expect(answers.getByRole("figure", { name: "Presupuesto por categoría" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Preguntar sobre: ERP financiero" })).toBeVisible();
});

test("varias cosas de una vez: se revisan y se aplican juntas", async ({ page }, {
  retry,
  repeatEachIndex,
}) => {
  const mark = `${retry + 1}.${repeatEachIndex + 1}`;
  await open(page, "/assistant");
  const question = page.getByRole("textbox", { name: "Tu pregunta" });
  await question.fill(`En ISO crea estas tareas: ordenar el archivo ${mark} y repasar los permisos ${mark}`);
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Aplicar las 2" }).click();
  await expect(page.getByRole("link", { name: "Ver la tarea" })).toHaveCount(2);
  await page.getByRole("link", { name: "Ver la tarea" }).first().click();
  await expect(page.getByRole("dialog").getByText(`Ordenar el archivo ${mark}`)).toBeVisible();

  await open(page, "/assistant");
  await question.fill(`Guarda una línea base «Antes de fiestas ${mark}» de ISO`);
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: /^Aplicar: Guardar la línea base/ }).click();
  await page.getByRole("link", { name: "Ver las líneas base" }).click();
  await expect(page.getByRole("dialog").getByText(`Antes de fiestas ${mark}`, { exact: true })).toBeVisible();
});

test("al volver con el copiloto abierto la página ya le guarda su sitio", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("atalaya.assistant", "true"));
  // El panel llega en su propio fichero, y esta vez tarda.
  let deliver = () => {};
  const delivered = new Promise<void>((done) => {
    deliver = done;
  });
  await page.route(/\/assets\/panel-[^/]+\.js$/, async (route) => {
    await delivered;
    await route.continue();
  });
  await open(page, "/");
  const question = page.getByRole("textbox", { name: "Tu pregunta" });
  await expect(question).toHaveCount(0);
  const width = async () => (await page.locator("main").boundingBox())?.width;
  const before = await width();
  deliver();
  await expect(question).toBeVisible();
  expect(await width()).toBe(before);
});
