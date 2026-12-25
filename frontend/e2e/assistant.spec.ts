import { DEMO, expect, open, projectPath, test } from "./base";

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
