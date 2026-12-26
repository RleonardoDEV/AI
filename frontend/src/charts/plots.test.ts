import { describe, expect, it } from "vitest";
import { valueHeight } from "@/charts/plots";

describe("el último valor de una línea", () => {
  const [above, below] = [100 - 11, 100 + 19];

  it("va encima de su punto", () => {
    expect(valueHeight(100, [], 200)).toBe(above);
    expect(valueHeight(100, [40, 160], 200)).toBe(above);
  });

  it("baja si el objetivo lo tacharía", () => {
    expect(valueHeight(100, [82], 200)).toBe(below);
  });

  it("se queda encima si debajo no cabe o hay otra línea", () => {
    expect(valueHeight(190, [172], 200)).toBe(179);
    expect(valueHeight(100, [82, 125], 200)).toBe(above);
  });
});
