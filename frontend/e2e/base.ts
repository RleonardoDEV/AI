import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { type Browser, test as base, expect, type Page } from "@playwright/test";

export { expect };
/** La sesión de la visita. Una por servidor, para poder lanzar dos tandas a la vez con `E2E_PORT`. */
export const DEMO = `node_modules/.cache/e2e-demo${process.env.E2E_PORT ?? ""}.json`;
/** Lo que exige el servidor a cada petición que cambia algo. */
export const CLIENT = { "X-Atalaya-Client": "web" };

/** Lo que tarda una persona en soltar el botón. Las pruebas pulsan y sueltan a la vez, y así no se ve
 * lo que se mueve en mitad de un clic. */
export const HUMAN = 120;
/** Una ventana en la que todo cabe: si hay que desplazarse, el navegador disimula lo que se mueve. */
export const TALL = { width: 1280, height: 3200 };

/** Un error en la consola del navegador también es un fallo, aunque la pantalla se vea bien. */
export const test = base.extend({
  page: async ({ page }, use) => {
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(String(error)));
    page.on("console", (message) => {
      // Que el servidor rechace algo es parte de la prueba. Y Safari avisa de lo que no entiende
      // de la etiqueta «viewport», que es solo para los otros.
      const isExpected = /Failed to load resource|ERR_INTERNET_DISCONNECTED|"interactive-widget"/.test(
        message.text(),
      );
      if (["error", "warning"].includes(message.type()) && !isExpected) problems.push(message.text());
    });
    await use(page);
    expect(problems, "errores en la consola").toEqual([]);
  },
});

/** La dirección de un proyecto de la demostración a partir de su código. */
export async function projectPath(page: Page, code: string, rest = ""): Promise<string> {
  const response = await page.request.get("/api/v1/projects");
  const projects = (await response.json()) as { id: string; code: string }[];
  const found = projects.find((project) => project.code === code);
  expect(found, `el proyecto ${code}`).toBeTruthy();
  return `/projects/${found?.id}${rest}`;
}

/** Abre una pantalla y espera a que tenga contenido, no solo su esqueleto. */
export async function open(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await expect(page.locator("h1").first()).toBeVisible();
  await expect(page.locator("main [aria-busy=true], main .skeleton")).toHaveCount(0);
}

/** Alguien sin cuenta: `newContext` hereda la sesión de las pruebas si no se le dice que no. */
export async function stranger(browser: Browser): Promise<Page> {
  const context = await browser.newContext({ locale: "es-ES", storageState: { cookies: [], origins: [] } });
  return context.newPage();
}

export async function pick(page: Page, menu: string | RegExp, item: string | RegExp): Promise<void> {
  await page.getByRole("button", { name: menu }).first().click();
  await page.locator(".menu:visible").locator("button, a").filter({ hasText: item }).first().click();
}

const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const RULES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];

interface Violation {
  id: string;
  nodes: { target: string[]; failureSummary?: string }[];
}

/** WCAG 2.2 AA en el estado en que esté la pantalla. */
export async function expectAccessible(page: Page): Promise<void> {
  await page.evaluate(axe);
  const violations = await page.evaluate(async (rules) => {
    const { axe } = globalThis as unknown as {
      axe: { run: (root: Document | Element, options: object) => Promise<{ violations: Violation[] }> };
    };
    const { violations } = await axe.run(document, { runOnly: rules, resultTypes: ["violations"] });
    // Una barra del cronograma a medio tapar por la columna fija no es un blanco pequeño: se
    // desplaza y se ve entera. Lo que cuenta es lo que mide cuando está a la vista.
    for (const violation of violations.filter(({ id }) => id === "target-size")) {
      const small = [];
      for (const node of violation.nodes) {
        const element = document.querySelector(node.target[0] ?? "");
        element?.scrollIntoView({ block: "center", inline: "center" });
        const again = element && (await axe.run(element, { runOnly: ["target-size"] }));
        if (!again || again.violations.length) small.push(node);
      }
      violation.nodes = small;
    }
    return violations;
  }, RULES);
  const found = violations.flatMap(({ id, nodes }) =>
    nodes.map((node) => `${id}: ${node.target.join(" ")} — ${node.failureSummary?.split("\n")[1]?.trim()}`),
  );
  expect(found, "accesibilidad").toEqual([]);
}
