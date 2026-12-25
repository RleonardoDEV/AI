import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// La interfaz habla siempre con su propio origen: en desarrollo, a través de este puente.
const proxy = { "^/(api|s|mcp)(/|$)": process.env.API_URL ?? "http://127.0.0.1:8000" };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, proxy },
  preview: { port: 4173, proxy },
  build: { target: "es2024", chunkSizeWarningLimit: 700 },
});
