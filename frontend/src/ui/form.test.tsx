import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import { Button } from "./button";
import { Form, type FormHandle, NumberField, parseNumber, SelectField, TextField, writeNumber } from "./form";

function Sample({ onSubmit }: { onSubmit: (name: string, hours: number | null) => unknown }) {
  return (
    <Form onSubmit={(values) => onSubmit(values.required("name"), values.number("hours"))}>
      <TextField name="name" label="Nombre" required missing="Escribe el nombre." />
      <NumberField name="hours" label="Horas" min={0} max={40} />
      <Button type="submit">Guardar</Button>
    </Form>
  );
}

describe("formulario", () => {
  it("si falta algo lo dice junto al campo, lleva el foco y no envía nada", async () => {
    const send = vi.fn();
    const user = userEvent.setup();
    render(<Sample onSubmit={send} />);
    await user.click(screen.getByRole("button", { name: "Guardar" }));
    const name = screen.getByLabelText("Nombre");
    expect(send).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(name);
    expect(name.getAttribute("aria-invalid")).toBe("true");
    const described = document.getElementById(name.getAttribute("aria-describedby") ?? "");
    expect(described?.textContent).toBe("Escribe el nombre.");
    // En cuanto se corrige, el error se va sin tener que volver a enviar.
    await user.type(name, "Portal");
    expect(screen.queryByText("Escribe el nombre.")).toBeNull();
  });

  it("entiende los números como se escriben aquí y avisa de los que se salen", async () => {
    const send = vi.fn();
    const user = userEvent.setup();
    render(<Sample onSubmit={send} />);
    await user.type(screen.getByLabelText("Nombre"), "Portal");
    const hours = screen.getByLabelText(/^Horas/);
    await user.type(hours, "41");
    await user.click(screen.getByRole("button", { name: "Guardar" }));
    expect(screen.getByText("El máximo es 40.")).toBeTruthy();
    await user.clear(hours);
    await user.type(hours, "7,5");
    await user.click(screen.getByRole("button", { name: "Guardar" }));
    expect(send).toHaveBeenCalledWith("Portal", 7.5);
  });

  it("lo que contesta el servidor se lee en el formulario, y se puede volver a intentar", async () => {
    const send = vi.fn().mockRejectedValueOnce(new ApiError("Ya existe uno así.", 409, "conflict"));
    const user = userEvent.setup();
    render(<Sample onSubmit={send} />);
    await user.type(screen.getByLabelText("Nombre"), "Portal{Enter}");
    expect((await screen.findByRole("alert")).textContent).toBe("Ya existe uno así.");
    await user.click(screen.getByRole("button", { name: "Guardar" }));
    expect(send).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("alert").textContent).toBe("");
  });

  it("pulsar dos veces no envía dos veces", async () => {
    let finish = () => {};
    const send = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    const user = userEvent.setup();
    render(<Sample onSubmit={send} />);
    await user.type(screen.getByLabelText("Nombre"), "Portal");
    await user.dblClick(screen.getByRole("button", { name: "Guardar" }));
    expect(send).toHaveBeenCalledTimes(1);
    finish();
  });
});

describe("números escritos a mano", () => {
  it.each([
    ["1.234,5", 1234.5],
    ["1234.5", 1234.5],
    ["1 234,5 €", 1234.5],
    ["1.234", 1234],
    ["12.5", 12.5],
    ["-3", -3],
    ["", null],
    ["doce", null],
  ])("%s", (text, value) => {
    expect(parseNumber(text)).toBe(value);
  });

  it("lo que se escribe en el campo se vuelve a leer igual", () => {
    for (const value of [0, 0.5, 1234.56, -7]) expect(parseNumber(writeNumber(value))).toBe(value);
  });
});

describe("lista cuyo valor de partida llega antes que sus opciones", () => {
  const ANA = { value: "ana", label: "Ana" };
  const LEO = { value: "leo", label: "Leo" };
  const handle = createRef<FormHandle>();
  const list = (options: { value: string; label: string }[]) => (
    <Form handle={handle} onSubmit={() => undefined}>
      <TextField name="name" label="Nombre" />
      <SelectField name="owner" label="Responsable" defaultValue="leo" options={options} />
    </Form>
  );
  const owner = () => screen.getByLabelText<HTMLSelectElement>("Responsable");

  it("queda elegido, y no cuenta como un cambio sin guardar", async () => {
    const { rerender } = render(list([]));
    rerender(list([ANA, LEO]));
    expect(owner().value).toBe("leo");
    expect(handle.current?.isDirty()).toBe(false);
    await userEvent.setup().selectOptions(owner(), "Ana");
    expect(handle.current?.isDirty()).toBe(true);
  });

  it("no pisa lo que ya se ha elegido", async () => {
    const { rerender } = render(list([ANA]));
    await userEvent.setup().selectOptions(owner(), "Ana");
    rerender(list([ANA, LEO]));
    expect(owner().value).toBe("ana");
  });
});
