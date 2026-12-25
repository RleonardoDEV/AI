import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, createPath } from "react-router";
import { RouterProvider } from "react-router/dom";
import { client, persistence } from "@/api/cache";
import "./app.css";
import { watchTheme } from "@/lib/theme";
import { reloadWhenOutdated, watchUpdates } from "@/lib/updates";
import { routes } from "./routes";

// Solo donde el navegador todavía no trae estas piezas del estándar.
if (!("commandForElement" in HTMLButtonElement.prototype)) void import("invokers-polyfill");
if (!("interestForElement" in HTMLButtonElement.prototype)) void import("interestfor");

const router = createBrowserRouter(routes);

watchTheme();
reloadWhenOutdated(() => {
  const next = router.state.navigation.location;
  return next ? createPath(next) : null;
});
// Primero la pantalla; lo de trabajar sin conexión puede esperar.
addEventListener("load", () => void watchUpdates(), { once: true });

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <PersistQueryClientProvider client={client} persistOptions={persistence}>
        <RouterProvider router={router} />
      </PersistQueryClientProvider>
    </StrictMode>,
  );
}
