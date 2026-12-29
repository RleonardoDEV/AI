import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { afterPress } from "./press";

const point = (type: string) => dispatchEvent(new Event(type));

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

it("espera a que se suelte, y lo hace una vez", () => {
  const run = vi.fn();
  point("pointerdown");
  afterPress(run);
  vi.advanceTimersByTime(5000);
  expect(run).not.toHaveBeenCalled();
  point("pointerup");
  // El clic sale en el mismo turno en que se suelta: hasta que no pasa, nada se mueve.
  expect(run).not.toHaveBeenCalled();
  vi.advanceTimersByTime(0);
  expect(run).toHaveBeenCalledTimes(1);
  point("pointerdown");
  point("pointerup");
  vi.runAllTimers();
  expect(run).toHaveBeenCalledTimes(1);
});

it("con el teclado, o si la pulsación acaba en desplazamiento, no se queda esperando", () => {
  const run = vi.fn();
  afterPress(run);
  vi.advanceTimersByTime(0);
  expect(run).toHaveBeenCalledTimes(1);
  point("pointerdown");
  afterPress(run);
  point("pointercancel");
  vi.advanceTimersByTime(0);
  expect(run).toHaveBeenCalledTimes(2);
});
