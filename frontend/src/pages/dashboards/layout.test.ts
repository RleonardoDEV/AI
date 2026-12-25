import { describe, expect, it } from "vitest";
import type { Widget } from "@/api/schema";
import { moved } from "@/lib/moved";
import { placesOf } from "./layout";

const chart = (width: number, type: "bar" | "stat" = "bar"): Widget => ({
  id: "abcd",
  width,
  spec: { type, dataset: "tasks" },
});

describe("reparto de un panel", () => {
  it("no deja huecos en la rejilla de dos columnas", () => {
    const places = placesOf([chart(2), chart(4), chart(1), chart(1), chart(2)]);
    expect(places.map((place) => place.medium)).toEqual([2, 2, 1, 1, 2]);
    expect(places.map((place) => place.large)).toEqual([2, 4, 1, 1, 2]);
  });

  it("en el teléfono solo las cifras van de dos en dos", () => {
    const places = placesOf([chart(1, "stat"), chart(1, "stat"), chart(1, "stat"), chart(1)]);
    expect(places.map((place) => place.small)).toEqual([1, 1, 2, 2]);
  });

  it("mueve sin perder nada", () => {
    expect(moved(["a", "b", "c", "d"], 0, 2)).toEqual(["b", "c", "a", "d"]);
    expect(moved(["a", "b", "c", "d"], 3, 0)).toEqual(["d", "a", "b", "c"]);
    expect(moved(["a", "b"], 1, 9)).toEqual(["a", "b"]);
  });
});
