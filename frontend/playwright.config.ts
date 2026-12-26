import { existsSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.E2E_PORT ?? 8123);
const baseURL = `http://127.0.0.1:${port}`;
const venv = "../backend/.venv/bin/python";
const python = process.env.PYTHON ?? (existsSync(venv) ? ".venv/bin/python" : "python");
// Una base de datos nueva en cada ejecución; con E2E_DATABASE_URL, la que se diga (vacía). Cada
// proceso de pruebas vuelve a leer este fichero, y solo el primero necesita la carpeta.
const isWorker = process.env.TEST_WORKER_INDEX !== undefined;
const folder = isWorker ? "" : mkdtempSync(join(tmpdir(), "atalaya-"));
const database = process.env.E2E_DATABASE_URL ?? `sqlite+aiosqlite:///${join(folder, "e2e.db")}`;

/**
 * Recorridos completos contra la aplicación como se instala: la interfaz compilada
 * (`npm run build`) servida por el propio servidor, con su CSP y su service worker.
 */
export default defineConfig({
  testDir: "e2e",
  outputDir: `node_modules/.cache/e2e${process.env.E2E_PORT ?? ""}`,
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["list"], ["html", { open: "never" }]] : "list",
  timeout: 45_000,
  expect: { timeout: 8_000 },
  use: {
    baseURL,
    locale: "es-ES",
    timezoneId: "Europe/Madrid",
    actionTimeout: 8_000,
    // Un menú que todavía se está abriendo «no está quieto»: Playwright desplaza la página para
    // reintentarlo, el menú se va con su botón y el clic cae en otro sitio.
    contextOptions: { reducedMotion: "reduce" },
    trace: process.env.CI ? "on-first-retry" : "off",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "demostración", testMatch: "demo.setup.ts" },
    {
      name: "escritorio",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1366, height: 820 } },
      testIgnore: "touch.spec.ts",
      dependencies: ["demostración"],
    },
    {
      name: "teléfono",
      use: { ...devices["Pixel 7"] },
      testMatch: ["screens.spec.ts", "touch.spec.ts", "long-names.spec.ts"],
      dependencies: ["demostración"],
    },
    // Safari y Firefox, donde estén instalados: `E2E_ALL=1 npm run e2e`.
    ...(process.env.E2E_ALL
      ? [
          {
            name: "safari",
            use: { ...devices["Desktop Safari"] },
            testMatch: ["screens.spec.ts", "plan.spec.ts", "charts.spec.ts"],
            dependencies: ["demostración"],
          },
          {
            name: "firefox",
            use: { ...devices["Desktop Firefox"] },
            testMatch: ["screens.spec.ts", "plan.spec.ts", "charts.spec.ts"],
            dependencies: ["demostración"],
          },
        ]
      : []),
  ],
  webServer: {
    command: `${python} -m uvicorn app.main:app --port ${port} --log-level warning`,
    cwd: "../backend",
    url: `${baseURL}/healthz`,
    timeout: 60_000,
    env: {
      APP_ENV: "local",
      LOG_LEVEL: "WARNING",
      WEB_DIST: "../frontend/dist",
      DATABASE_URL: database,
    },
  },
});
