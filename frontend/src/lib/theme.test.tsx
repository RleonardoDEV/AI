import { beforeEach, expect, test, vi } from "vitest";

// Un sistema en claro que se puede poner en oscuro con la aplicación abierta.
const system = { matches: false, change: () => undefined as unknown };
const setDark = vi.fn<(isDark: boolean) => void>();
let theme: typeof import("./theme");

beforeEach(async () => {
  system.matches = false;
  setDark.mockClear();
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return system.matches;
    },
    addEventListener: (_: string, listener: () => void) => {
      system.change = listener;
    },
  }));
  vi.stubGlobal("SystemBars", { setDark });
  vi.resetModules();
  theme = await import("./theme");
});

test("en Android, las barras del sistema van con el tema de la página", () => {
  theme.watchTheme();
  expect(setDark).toHaveBeenLastCalledWith(false);
  system.matches = true;
  system.change();
  expect(setDark).toHaveBeenLastCalledWith(true);

  // Lo elegido en la aplicación manda sobre lo que diga el sistema.
  theme.setTheme("light");
  expect(setDark).toHaveBeenLastCalledWith(false);
  theme.setTheme("system");
  expect(setDark).toHaveBeenLastCalledWith(true);
});
