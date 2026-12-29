import { afterEach, expect, test, vi } from "vitest";
import { withScheme } from "./platform";

afterEach(() => vi.unstubAllGlobals());

async function needsHttpsOn(navigator: { platform: string; userAgent: string }) {
  vi.stubGlobal("navigator", navigator);
  vi.resetModules();
  return (await import("./platform")).needsHttps;
}

test.each([
  ["proyectos.empresa.com", "https://proyectos.empresa.com"],
  ["192.168.1.20:8000", "https://192.168.1.20:8000"],
  ["localhost:8000", "http://localhost:8000"],
  ["127.0.0.1", "http://127.0.0.1"],
  ["localhost.empresa.com", "https://localhost.empresa.com"],
  ["http://192.168.1.20:8000", "http://192.168.1.20:8000"],
  ["HTTPS://proyectos.empresa.com", "HTTPS://proyectos.empresa.com"],
])("%s se completa como %s", (typed, address) => {
  expect(withScheme(typed)).toBe(address);
});

test("en Android explica que sin cifrar no se conecta a ningún sitio", async () => {
  const needsHttps = await needsHttpsOn({ platform: "Linux armv81", userAgent: "Linux; Android 17" });
  expect(needsHttps("http://192.168.1.20:8000")).toMatch(/^En Android/);
  expect(needsHttps("https://proyectos.empresa.com")).toBeNull();
});

test("en Mac, solo lo dice de lo que está fuera de la red local", async () => {
  const needsHttps = await needsHttpsOn({ platform: "MacIntel", userAgent: "Macintosh" });
  const local = ["192.168.1.20:8000", "localhost:8000", "servidor:8000", "servidor.local", "[fe80::1]:8000"];
  expect(local.map((host) => needsHttps(`http://${host}`))).toEqual(local.map(() => null));
  expect(needsHttps("http://proyectos.empresa.com:8000/")).toMatch(/^En Mac/);
  expect(needsHttps("https://proyectos.empresa.com")).toBeNull();
});

test("en los demás no hay nada que explicar", async () => {
  const needsHttps = await needsHttpsOn({ platform: "Win32", userAgent: "Windows NT 10.0" });
  expect(needsHttps("http://proyectos.empresa.com")).toBeNull();
});
