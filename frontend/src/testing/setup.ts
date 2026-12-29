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

// Ni ventanas ni capas: aquí basta con saber si están abiertas.
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  if (!this.open) return;
  this.open = false;
  this.dispatchEvent(new Event("close"));
};
HTMLElement.prototype.showPopover = () => undefined;
HTMLElement.prototype.hidePopover = () => undefined;
HTMLElement.prototype.scrollIntoView = () => undefined;

afterEach(() => {
  cleanup();
  localStorage.clear();
});
