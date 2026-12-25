import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

const here = (path: string) => fileURLToPath(new URL(path, import.meta.url));

// La interfaz habla siempre con su propio origen: en desarrollo, a través de este puente.
const proxy = { "^/(api|s|mcp)(/|$)": process.env.API_URL ?? "http://127.0.0.1:8000" };

/** Apunta en el service worker los ficheros que forman esta versión, y una huella de todos. */
function offline(): Plugin {
  // Lo que se pide solo si hace falta no se descarga por adelantado.
  const isKept = (path: string) => !/vietnamese|\.map$|^sw\.js$|^icons\/.*512/.test(path);
  return {
    name: "atalaya-offline",
    apply: "build",
    writeBundle({ dir = "dist" }) {
      const paths = readdirSync(dir, { recursive: true, withFileTypes: true })
        .filter((entry) => entry.isFile())
        .map((entry) => join(entry.parentPath, entry.name).slice(dir.length + 1))
        .map((path) => path.replaceAll("\\", "/"))
        .filter(isKept)
        .sort();
      const hash = createHash("sha256");
      for (const path of paths) hash.update(path).update(readFileSync(join(dir, path)));
      const urls = paths.map((path) => (path === "index.html" ? "/" : `/${path}`));
      const worker = join(dir, "sw.js");
      writeFileSync(
        worker,
        readFileSync(worker, "utf8")
          .replaceAll("__FILES__", JSON.stringify(urls))
          .replaceAll("__BUILD__", JSON.stringify(hash.digest("hex").slice(0, 12))),
      );
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), offline()],
  resolve: { alias: { "@": here("./src") } },
  server: { port: 5173, proxy },
  preview: { port: 4173, proxy },
  build: {
    target: "es2024",
    chunkSizeWarningLimit: 700,
    rolldownOptions: {
      input: { index: here("./index.html"), sw: here("./src/sw.ts") },
      output: {
        // El service worker manda sobre la carpeta en la que está: tiene que ir en la raíz.
        entryFileNames: ({ name }) => (name === "sw" ? "sw.js" : "assets/[name]-[hash].js"),
      },
    },
  },
  test: {
    projects: [
      // Lo que solo son cuentas y textos no necesita un navegador, ni de mentira.
      { extends: true, test: { name: "cuentas", include: ["src/**/*.test.ts"], environment: "node" } },
      {
        extends: true,
        test: {
          name: "piezas",
          include: ["src/**/*.test.tsx"],
          environment: "jsdom",
          setupFiles: ["src/testing/setup.ts"],
        },
      },
    ],
  },
});
