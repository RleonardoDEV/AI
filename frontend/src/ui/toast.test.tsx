import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Dialog } from "./dialog";
import { Toaster, toast } from "./toast";

function Screen() {
  const [isOpen, setOpen] = useState(true);
  return (
    <>
      {isOpen && (
        <Dialog title="Líneas base" onClose={() => setOpen(false)}>
          Contenido
        </Dialog>
      )}
      <Toaster />
    </>
  );
}

describe("avisos con una ventana abierta", () => {
  it("esperan a que se cierre, en vez de tapar sus botones", async () => {
    const user = userEvent.setup();
    const undo = vi.fn();
    render(<Screen />);
    act(() => toast("Plan guardado", { undo }));
    expect(screen.queryByText("Plan guardado")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Cerrar", hidden: true }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Deshacer", hidden: true }));
    expect(undo).toHaveBeenCalledOnce();
    expect(screen.queryByText("Plan guardado")).toBeNull();
  });

  it("un error sale dentro, y no se repite fuera al cerrarla", async () => {
    const user = userEvent.setup();
    render(<Screen />);
    act(() => toast("Alguien ha borrado esta línea base", { isError: true }));
    const alert = within(screen.getByRole("dialog")).getByRole("alert");
    expect(alert.textContent).toContain("Alguien ha borrado esta línea base");
    await user.click(screen.getByRole("button", { name: "Cerrar", hidden: true }));
    expect(screen.queryByText("Alguien ha borrado esta línea base")).toBeNull();
  });
});
