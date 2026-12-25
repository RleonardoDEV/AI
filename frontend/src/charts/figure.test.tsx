import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { ChartData, ChartType } from "@/api/schema";
import { show } from "@/testing/app";
import { ChartFigure } from "./figure";

const CATEGORIES = [
  { key: "2026-10", label: "oct" },
  { key: "2026-11", label: "nov" },
  { key: "2026-12", label: "dic" },
];
const base: ChartData = {
  title: "Horas por mes",
  type: "bar",
  as_of: "2026-12-24",
  is_empty: false,
  x: { kind: "time", label: "Mes" },
  y: { kind: "number", label: "Horas", unit: "hours" },
  categories: CATEGORIES,
  series: [
    { key: "p", label: "Previstas", values: [10, 20, 30] },
    { key: "r", label: "Reales", values: [12, null, 25] },
  ],
};

describe("figura", () => {
  it.each<ChartType>(["bar", "line", "area"])("dibuja un gráfico de tipo %s con nombre y leyenda", (type) => {
    show(<ChartFigure data={{ ...base, type }} />);
    expect(screen.getByRole("img", { name: "Horas por mes" }).querySelector("path, rect")).toBeTruthy();
    const figure = screen.getByRole("figure", { name: "Horas por mes" });
    for (const name of ["Previstas", "Reales"]) expect(within(figure).getByText(name)).toBeTruthy();
  });

  it("se recorre con el teclado, y dice cada dato con su serie", async () => {
    const user = userEvent.setup();
    show(<ChartFigure data={base} />);
    const slider = screen.getByRole("slider", { name: /Horas por mes/ });
    expect(slider.getAttribute("aria-valuemax")).toBe("3");
    slider.focus();
    await user.keyboard("{End}");
    expect(slider.getAttribute("aria-valuenow")).toBe("3");
    const said = slider.getAttribute("aria-valuetext")?.replaceAll("\u00a0", " ");
    expect(said).toMatch(/^dic: .*Previstas 30 h.*Reales 25 h/);
  });

  it("sin datos explica por qué en lugar de dibujar unos ejes vacíos", () => {
    show(<ChartFigure data={{ ...base, is_empty: true, notes: ["Nadie ha apuntado horas."] }} />);
    expect(screen.getByText("Nadie ha apuntado horas.")).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("una estimación no se presenta como un hecho", () => {
    show(<ChartFigure data={{ ...base, claim: "PREDICTION" }} />);
    expect(screen.getAllByText("Previsión").length).toBeGreaterThan(0);
  });
});
