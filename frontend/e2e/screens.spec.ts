import type { Page } from "@playwright/test";
import { DEMO, expect, expectAccessible, open, projectPath, test } from "./base";

test.use({ storageState: DEMO });

/** Como en una red de verdad: cada respuesta tarda lo suyo, y siempre lo mismo. */
async function slowly(page: Page): Promise<void> {
  await page.route("**/api/v1/**", async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith("/events")) return route.continue();
    const mix = [...pathname].reduce((sum, letter) => (sum * 31 + letter.charCodeAt(0)) >>> 0, 7);
    await new Promise((resolve) => setTimeout(resolve, 20 + (mix % 180)));
    // La página puede haberse cerrado entretanto.
    await route.continue().catch(() => undefined);
  });
}

/** Cuánto ha saltado la pantalla mientras llegaban los datos (CLS). Solo Chromium lo mide. */
async function watchJumps(page: Page): Promise<() => Promise<number>> {
  await page.addInitScript(() => {
    const seen = globalThis as unknown as { jumps: number };
    seen.jumps = 0;
    if (!PerformanceObserver.supportedEntryTypes.includes("layout-shift")) return;
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) seen.jumps += (entry as unknown as { value: number }).value;
    }).observe({ type: "layout-shift", buffered: true });
  });
  return () => page.evaluate(() => (globalThis as unknown as { jumps: number }).jumps);
}

/** Lo que se sale por la derecha, si con ello la página se desplaza de lado. */
async function stickingOut(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const { scrollWidth, clientWidth } = document.documentElement;
    if (scrollWidth <= clientWidth) return [];
    const isClipped = (element: Element): boolean => {
      const parent = element.parentElement;
      return parent !== null && (getComputedStyle(parent).overflowX !== "visible" || isClipped(parent));
    };
    const outside = [...document.querySelectorAll("body *")]
      .filter((element) => element.getBoundingClientRect().right > clientWidth && !isClipped(element))
      .map((element) => `${element.tagName} «${element.textContent?.trim().slice(0, 40)}»`);
    return [`${scrollWidth - clientWidth} px de más`, ...outside];
  });
}

/** La primera ficha de una lista: la dirección lleva un identificador que cambia cada vez. */
const first = (list: string) => async (page: Page) => {
  await open(page, list);
  const href = await page.locator(`main a[href^="${list}/"]`).first().getAttribute("href");
  expect(href).toBeTruthy();
  return href ?? list;
};
const erp =
  (rest = "") =>
  (page: Page) =>
    projectPath(page, "ERP", rest);

const SCREENS: [name: string, path: string | ((page: Page) => Promise<string>)][] = [
  ["Cartera", "/"],
  ["Cartera en tabla", "/?view=table"],
  ["Cartera por salud", "/?view=health"],
  ["Mi trabajo", "/work"],
  ["Bandeja", "/inbox"],
  ["Alertas", "/alerts"],
  ["Resumen del proyecto", erp()],
  ["Cronograma", erp("/plan?view=gantt")],
  ["Tabla del plan", erp("/plan?view=table")],
  ["Tablero", erp("/plan?view=board")],
  ["Ficha de tarea", erp("/plan?item=B4")],
  ["Registro", erp("/register")],
  ["Equipo", erp("/team")],
  ["Finanzas", erp("/finance")],
  ["Pronóstico", erp("/forecast")],
  ["Documentos", erp("/documents")],
  ["Objetivos", "/goals"],
  ["Ficha de objetivo", first("/goals")],
  ["Informes", "/reports"],
  ["Informe", first("/reports")],
  ["Paneles", "/dashboards"],
  ["Panel", first("/dashboards")],
  ["KPI", "/kpis"],
  ["Rutinas", "/routines"],
  ["Copiloto", "/assistant"],
  ["Tu cuenta", "/settings"],
  ["Conectar otras aplicaciones", "/settings/connect"],
  ["Enlaces públicos", "/settings/links"],
  ["Espacio", "/settings/workspace"],
  ["Personas", "/settings/people"],
  ["Actividad", "/settings/activity"],
];

for (const scheme of ["light", "dark"] as const) {
  test.describe(scheme === "light" ? "claro" : "oscuro", () => {
    test.use({ colorScheme: scheme });
    for (const [name, path] of SCREENS) {
      test(name, async ({ page }) => {
        const at = typeof path === "string" ? path : await path(page);
        const jumps = await watchJumps(page);
        await slowly(page);
        await open(page, at);
        await expect(page.getByText("No se ha podido", { exact: false })).toHaveCount(0);
        expect(await jumps(), "nada salta mientras llegan los datos").toBeLessThan(0.05);
        expect(await stickingOut(page), "la página no se desplaza de lado").toEqual([]);
        await expectAccessible(page);
      });
    }
  });
}
