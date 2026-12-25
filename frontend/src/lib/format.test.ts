import { describe, expect, test } from "vitest";
import { addMonths, addWorkdays, fromDay, startOfWeek, toDay, weekdayOf } from "./dates";
import * as f from "./format";

/** Los espacios de las cifras no se parten; aquí se comparan como espacios normales. */
const plain = (text: string) => text.replaceAll(f.NBSP, " ");

describe("cifras", () => {
  test.each([
    [1234.5, 1, "1234,5"],
    [12345, 0, "12.345"],
    [96.5, 0, "97"],
    [-96.5, 0, "-97"],
    [1.005, 2, "1,01"],
    [-0.4, 0, "0"],
    [1234567.891, 2, "1.234.567,89"],
  ])("number(%d, %d)", (value, decimals, text) => {
    expect(f.number(value, decimals)).toBe(text);
  });

  test.each([
    [62, "pct", "62 %"],
    [62.04, "pct", "62 %"],
    [62.25, "pct", "62,3 %"],
    [1, "days", "1 día"],
    [2.5, "days", "2,5 días"],
    [0.9, "ratio", "0,90"],
    [184000, "currency", "184.000 €"],
    [12.4, "hours", "12 h"],
    [1, "points", "1 punto"],
    [null, "pct", "sin datos"],
    [99.7, "chance", "más del 99 %"],
    [0.2, "chance", "menos del 1 %"],
  ])("quantity(%s, %s)", (value, unit, text) => {
    expect(plain(f.quantity(value, unit))).toBe(text);
  });

  test.each([
    [1_240_000, "currency", "1,2 M€"],
    [320_400, "currency", "320 mil €"],
    [9_800, "currency", "9800 €"],
    [45, "pct", "45 %"],
    [25_300, "hours", "25 mil h"],
  ])("compact(%d, %s)", (value, unit, text) => {
    expect(plain(f.compact(value, unit))).toBe(text);
  });

  test("otras monedas", () => {
    expect(plain(f.compact(2_500_000, "currency", "USD"))).toBe("2,5 M US$");
    expect(plain(f.money(1500, "CHF"))).toBe("1500 CHF");
  });

  test("una variación de porcentaje son puntos", () => {
    expect(plain(f.change(3.2, "pct"))).toBe("+3,2 puntos");
    expect(plain(f.change(-1, "pct"))).toBe("-1 punto");
    expect(plain(f.change(0, "pct"))).toBe("0 puntos");
    expect(plain(f.change(12.4, "chance"))).toBe("+12 puntos");
  });
});

test("una cifra después de «de»", () => {
  expect(plain(f.of(f.chance(97)))).toBe("del 97 %");
  expect(plain(f.of(f.chance(99.9)))).toBe("de más del 99 %");
  expect(f.of("0,83")).toBe("de 0,83");
});

describe("día y hora", () => {
  const at = (day: string, time: string) =>
    plain(f.dayAndTime(new Date(`${day}T${time}`).toISOString(), "2026-12-25"));
  test("cerca, con palabras", () => {
    expect(at("2026-12-25", "18:22")).toBe("hoy a las 18:22");
    expect(at("2026-12-26", "08:00")).toBe("mañana a las 8:00");
    expect(at("2026-12-28", "08:00")).toBe("el lunes a las 8:00");
    expect(at("2026-12-24", "13:05")).toBe("ayer a las 13:05");
    expect(at("2026-12-28", "01:30")).toBe("el lunes a la 1:30");
  });
  test("lejos o ya pasado, con la fecha", () => {
    expect(at("2027-01-01", "08:00")).toBe("el 1 ene a las 8:00");
    expect(at("2026-12-19", "07:12")).toBe("el 19 dic a las 7:12");
  });
});

describe("fechas", () => {
  test("nombres", () => {
    expect(plain(f.shortDate("2026-09-03"))).toBe("3 sep 2026");
    expect(f.longDate("2026-12-24")).toBe("24 de diciembre de 2026");
    expect(f.weekday("2026-12-24")).toBe("jueves");
  });

  test("cercanas", () => {
    expect(f.relativeDay("2026-12-24", "2026-12-24")).toBe("hoy");
    expect(f.relativeDay("2026-12-28", "2026-12-24")).toBe("el lunes");
    expect(f.relativeDay("2027-01-10", "2026-12-24")).toBe("en 17 días");
    expect(f.relativeDay("2026-12-20", "2026-12-24")).toBe("hace 4 días");
  });

  test("cálculo sin zonas horarias", () => {
    expect(fromDay(toDay("2027-03-28") + 1)).toBe("2027-03-29");
    expect(weekdayOf("2026-12-24")).toBe(3);
    expect(startOfWeek("2026-12-27")).toBe("2026-12-21");
    expect(addMonths("2027-01-31", 1)).toBe("2027-02-28");
    expect(addWorkdays("2026-12-24", 1, new Set(["2026-12-25"]))).toBe("2026-12-28");
    expect(addWorkdays("2026-12-28", -1, new Set(["2026-12-25"]))).toBe("2026-12-24");
  });
});

test("listas en español", () => {
  expect(f.listed(["Ana", "Luis", "Inés"])).toBe("Ana, Luis e Inés");
  expect(f.listed(["Ana", "Hierro"])).toBe("Ana y Hierro");
  expect(f.fold("Líneas Básicas")).toBe("lineas basicas");
  const people = ["Hugo Santamaría", "Ana de Marcos", "Marcos Iturbe", "Sara Belmonte"];
  const found = (query: string) => f.bestMatches(people, query, (name) => name);
  expect(found("mar")).toEqual(["Marcos Iturbe", "Ana de Marcos", "Hugo Santamaría"]);
  expect(found("")).toEqual(people);
  expect(found("nadie")).toEqual([]);
  expect(f.initials("Carmen Luján")).toBe("CL");
});
