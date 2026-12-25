// Lo que jsdom no trae y las piezas necesitan para dibujarse.
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal("ResizeObserver", ResizeObserverStub);

// Sin maquetación todo mide cero, y un gráfico sin ancho no se dibuja.
Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 640 });

afterEach(() => {
  cleanup();
  localStorage.clear();
});
