import type { Page } from "@playwright/test";
import { CLIENT, expect, open, test } from "./base";

// Con su propia copia de la demostración: un proyecto así estorbaría en las demás pruebas.
test.use({ storageState: { cookies: [], origins: [] } });

const WORD = "ACTUALIZACION_SISTEMA_GESTION_DOCUMENTAL_2026_2027_FASE_II_DEFINITIVO_v3";
const TEXT =
  "Renovación integral de la infraestructura de comunicaciones, del centro de proceso de datos y de los puestos de trabajo de todas las delegaciones territoriales, con su puesta en marcha";
/** Un nombre al límite de lo que se admite: primero sin un solo espacio, y después una frase. */
const long = (size: number) => `${WORD.slice(0, size * 0.45)} ${TEXT} ${TEXT}`.slice(0, size).trim();
const day = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);

async function create<T extends object = { id: string }>(page: Page, path: string, data: object): Promise<T> {
  const response = await page.request.post(`/api/v1${path}`, {
    data,
    headers: { ...CLIENT, Origin: new URL(test.info().project.use.baseURL ?? "").origin },
  });
  expect(response.ok(), `${path}: ${response.status()} ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

/** Lo que no cabe: la página o un cuadro más anchos que su sitio, y textos cortados o en vertical. */
const misfits = (page: Page) =>
  page.evaluate(() => {
    const wide = document.documentElement.clientWidth;
    const found: string[] = [];
    if (document.documentElement.scrollWidth > wide)
      found.push(`la página mide ${document.documentElement.scrollWidth}`);
    for (const box of document.querySelectorAll("dialog[open] *")) {
      const { overflowY } = getComputedStyle(box);
      if (/auto|scroll/.test(overflowY) && box.scrollWidth > box.clientWidth + 1)
        found.push(`el cuadro mide ${box.scrollWidth}`);
    }
    const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = texts.nextNode(); node; node = texts.nextNode()) {
      const holder = node.parentElement;
      const text = node.textContent?.trim();
      if (!text || !holder?.checkVisibility() || holder.closest("svg, option, .sr-only, dialog:not([open])"))
        continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      const lines = new Set(
        [...range.getClientRects()].filter((line) => line.width > 0).map((line) => line.top),
      ).size;
      if (lines > 2 && text.length / lines <= 4) found.push(`«${text}» está en vertical`);
      // Lo que se desplaza por dentro o acaba en puntos suspensivos está en su sitio.
      let isHeld = false;
      for (let box: Element | null = holder; box && !isHeld; box = box.parentElement) {
        const { overflowX, textOverflow } = getComputedStyle(box);
        isHeld = /auto|scroll/.test(overflowX) || textOverflow === "ellipsis";
      }
      if (!isHeld && range.getBoundingClientRect().right > wide + 1)
        found.push(`«${text.slice(0, 40)}» se sale`);
    }
    return found;
  });

test("con todos los nombres al límite, todo cabe en su sitio", async ({ page }) => {
  await create(page, "/auth/demo", { client: "web" });
  const { id } = await create(page, "/projects", {
    name: long(160),
    code: "LARGUISIMO-26",
    client: long(120),
    manager: long(120),
    start_date: day(-60),
    target_end: day(50),
  });
  const project = `/projects/${id}`;
  let last: string | undefined;
  for (const status of ["IN_PROGRESS", "BLOCKED", "NOT_STARTED"]) {
    const task = await create<{ key: string }>(page, `${project}/tasks`, {
      title: long(240),
      phase: long(80),
      owner: long(120),
      status,
      priority: "HIGH",
      planned_start: day(-20),
      planned_end: day(-5),
      estimated_hours: 123_456.5,
      blocked_reason: status === "BLOCKED" ? long(240) : null,
      depends_on: last ? [last] : [],
    });
    last = task.key;
  }
  await create(page, `${project}/risks`, {
    description: long(600),
    mitigation: long(400),
    owner: long(120),
    probability: "HIGH",
    impact: "HIGH",
  });
  const goal = await create(page, "/goals", {
    name: long(160),
    starts_on: day(-30),
    ends_on: day(60),
    project_ids: [id],
    results: [{ kpi: "progress", target: 95 }],
  });
  const report = await create(page, "/reports", {
    template: "weekly",
    project_ids: [id],
    title: long(200),
    audience: long(120),
    days: 7,
  });
  const chart = (type: string, width: number) => ({
    id: `grafico-${type}`,
    kind: "chart",
    width,
    title: long(120),
    spec: {
      dataset: "tasks",
      type,
      x: { field: "owner" },
      measures: [{ field: "estimated_hours", agg: "sum" }],
    },
  });
  const panel = await create(page, "/dashboards", {
    name: long(120),
    description: long(240),
    is_shared: true,
    widgets: [chart("bar", 2), chart("share", 1), chart("table", 1)],
  });

  for (const path of [
    "/",
    "/?view=table",
    "/work",
    project,
    `${project}/plan?view=table&item=${last}`,
    `${project}/plan?view=board`,
    `${project}/register`,
    `${project}/forecast`,
    `/goals/${goal.id}`,
    "/reports",
    `/reports/${report.id}`,
    `/dashboards/${panel.id}?project=${id}`,
  ]) {
    await open(page, path);
    await expect.poll(() => misfits(page), path).toEqual([]);
  }
});
