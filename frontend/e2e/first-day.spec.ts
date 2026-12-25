import { expect, open, pick, stranger, test } from "./base";

// Una instalación vacía solo se estrena una vez: los pasos van en orden y no se repiten.
test.describe.configure({ mode: "serial", retries: 0 });

const EMAIL = "ada@example.com";
const PASSWORD = "una frase bien larga";
const ACCOUNT = "node_modules/.cache/e2e-ada.json";
let invitation = "";

test("se crea el espacio con la primera cuenta", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Nombre de la organización o del equipo").fill("Estudio Norte");
  await page.getByLabel("Tu nombre").fill("Ada Prieto");
  await page.getByLabel("Correo").fill(EMAIL);
  const password = page.getByLabel("Contraseña", { exact: true });
  await password.pressSequentially("corta");
  await page.getByRole("button", { name: "Crear el espacio" }).click();
  await expect(password).toHaveAttribute("aria-invalid", "true");
  await password.fill(PASSWORD);
  await page.getByRole("button", { name: "Crear el espacio" }).click();
  await expect(page.getByRole("link", { name: "Mi trabajo" }).first()).toBeVisible();
  await page.context().storageState({ path: ACCOUNT });
});

test.describe("con la cuenta ya creada", () => {
  test.use({ storageState: ACCOUNT });

  test("un proyecto, sus tareas y lo que queda a mi nombre", async ({ page }) => {
    await open(page, "/?new=blank");
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Nombre", { exact: true }).fill("Web nueva");
    await dialog.getByRole("button", { name: /^Crear/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Web nueva" })).toBeVisible();

    await page
      .getByRole("button", { name: /Nueva tarea|Añadir una tarea|Añadir la primera/ })
      .first()
      .click();
    await dialog.getByLabel("Qué hay que hacer").fill("Escribir los textos");
    await dialog.getByLabel("Responsable").fill("Ada Prieto");
    await dialog.getByRole("button", { name: /^(Añadir|Crear)/ }).click();
    await expect(page.getByRole("button", { name: /Escribir los textos/ }).first()).toBeVisible();
    // El plan deja de estar vacío, y eso no puede volver a abrir la ventana.
    await expect(dialog).toHaveCount(0);

    await page.getByRole("link", { name: "Equipo", exact: true }).click();
    await page.getByRole("button", { name: "Añadir persona" }).click();
    await dialog.getByLabel("Nombre", { exact: true }).fill("Leo Marín");
    await dialog.getByRole("button", { name: /^Añadir/ }).click();
    await expect(page.getByRole("rowheader", { name: /Leo Marín/ })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Cancelar" })).toHaveCount(0);
    if (await dialog.count()) await dialog.getByRole("button", { name: "Cerrar" }).click();

    await page.getByRole("link", { name: "Mi trabajo" }).first().click();
    await page.getByRole("button", { name: "Terminar «Escribir los textos»" }).click();
    await expect(page.getByRole("button", { name: "Deshacer" })).toBeVisible();
  });

  test("se invita a otra persona", async ({ page }) => {
    await open(page, "/settings/people");
    await page.getByRole("button", { name: "Invitar" }).click();
    await page.getByLabel("Nombre", { exact: true }).fill("Leo Marín");
    await page.getByLabel("Correo").fill("leo@example.com");
    await page.getByRole("button", { name: "Crear la invitación" }).click();
    invitation = await page.getByRole("textbox", { name: "Enlace" }).inputValue();
    expect(invitation).toContain("/invitation/");
  });
});

test("quien acepta la invitación entra, y no ve lo que solo lleva la administración", async ({ browser }) => {
  const page = await stranger(browser);
  await page.goto(invitation);
  await page.getByLabel("Contraseña nueva").fill("la frase de leo es larga");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page.getByRole("link", { name: "Mi trabajo" }).first()).toBeVisible();
  await open(page, "/settings");
  const sections = page.getByRole("navigation", { name: "Apartados de los ajustes" });
  await expect(sections.getByRole("link", { name: "Personas" })).toHaveCount(0);
  // Nadie le ha dado acceso al proyecto: para esa persona no existe.
  const projects = await page.request.get("/api/v1/projects");
  expect(await projects.json()).toEqual([]);
});

test("un código abre la misma cuenta en otro dispositivo, una sola vez", async ({ browser }) => {
  const context = await browser.newContext({ locale: "es-ES", storageState: ACCOUNT });
  const page = await context.newPage();
  await open(page, "/settings");
  await page.getByRole("button", { name: "Entrar en otro dispositivo" }).click();
  const shown = page.getByRole("dialog").getByText(/^[0-9A-Z]{4}-[0-9A-Z]{4}$/);
  const code = (await shown.innerText()).trim();

  const other = await stranger(browser);
  await other.goto("/");
  await other.getByRole("button", { name: "Entra con un código" }).click();
  await other.getByLabel("Código").fill(code.toLowerCase());
  await other.getByRole("button", { name: "Entrar", exact: true }).click();
  await expect(other.getByRole("link", { name: "Mi trabajo" }).first()).toBeVisible();

  const third = await stranger(browser);
  await third.goto("/");
  await third.getByRole("button", { name: "Entra con un código" }).click();
  await third.getByLabel("Código").fill(code);
  await third.getByRole("button", { name: "Entrar", exact: true }).click();
  await expect(third.getByRole("alert")).toContainText("no es correcto o ha caducado");
});

test("al salir no queda nada en el navegador, y se vuelve a entrar con la contraseña", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Correo").fill(EMAIL);
  await page.getByLabel("Contraseña", { exact: true }).fill("esta no es");
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("no son correctos");
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  await expect(page.getByRole("link", { name: "Web nueva" }).first()).toBeVisible();
  await pick(page, /Ada Prieto/, "Cerrar sesión");
  await page.locator("dialog[open]").getByRole("button", { name: "Cerrar sesión" }).click();
  await expect(page.getByRole("heading", { name: "Entrar" })).toBeVisible();
  expect((await page.request.get("/api/v1/projects")).status()).toBe(401);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Entrar" })).toBeVisible();
  await expect(page.getByText("Web nueva")).toHaveCount(0);
});
