import { describe, expect, it } from "vitest";
import { daysIn } from "./holidays";

describe("festivos pegados de cualquier sitio", () => {
  it.each([
    ["2027-01-06", ["2027-01-06"]],
    ["1/1/2027, 6/1/2027 y 15-8-27", ["2027-01-01", "2027-01-06", "2027-08-15"]],
    ["1 de enero de 2027\n6 de enero", ["2027-01-01", "2027-01-06"]],
    ["Festivos de 2028: 1 de enero (Año Nuevo), 1 may, 25 dic.", ["2028-01-01", "2028-05-01", "2028-12-25"]],
    ["12 de octubre; 12 de octubre", ["2027-10-12"]],
  ])("%s", (text, days) => {
    expect(daysIn(text, 2027)).toEqual(days);
  });

  it("lo que no es una fecha se ignora", () => {
    expect(daysIn("31 de abril, 45/13/2027, 3 personas, 8 marcianos, 10 may be", 2027)).toEqual([
      "2027-05-10",
    ]);
    expect(daysIn("sin fechas", 2027)).toEqual([]);
  });
});
