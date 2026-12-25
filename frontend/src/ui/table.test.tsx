import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { type Column, DataTable } from "./table";

interface Row {
  id: string;
  name: string;
  cost: number | null;
}
const ROWS: Row[] = [
  { id: "a", name: "Óscar", cost: 20 },
  { id: "b", name: "ana", cost: null },
  { id: "c", name: "Zoe", cost: 3 },
];
const COLUMNS: Column<Row>[] = [
  { key: "name", label: "Persona", sort: (row) => row.name, cell: (row) => row.name },
  { key: "cost", label: "Coste", isNumber: true, sort: (row) => row.cost, cell: (row) => row.cost ?? "—" },
];

const order = () =>
  screen
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell")[0]?.textContent);

it("ordena con un botón en la cabecera y lo que no tiene dato va siempre al final", async () => {
  const user = userEvent.setup();
  render(<DataTable label="Personas" rows={ROWS} columns={COLUMNS} rowKey={(row) => row.id} />);
  expect(order()).toEqual(["Óscar", "ana", "Zoe"]);

  await user.click(screen.getByRole("button", { name: "Persona" }));
  // Sin distinguir mayúsculas ni tildes.
  const up = order();
  expect([up, [...up].reverse()]).toContainEqual(["ana", "Óscar", "Zoe"]);

  const cost = screen.getByRole("columnheader", { name: "Coste" });
  await user.click(within(cost).getByRole("button"));
  const first = cost.getAttribute("aria-sort");
  expect(order().at(-1)).toBe("ana");
  await user.click(within(cost).getByRole("button"));
  expect(cost.getAttribute("aria-sort")).not.toBe(first);
  expect(order().at(-1)).toBe("ana");
});
