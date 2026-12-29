import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { EditArea, EditNumber } from "./edit";

/** Como en la ficha de una tarea: el cambio se ve al momento y, si no se guarda, se deshace. */
function Sheet({ save }: { save: (text: string | null) => Promise<boolean> }) {
  const [text, setText] = useState<string | null>("Antes");
  return (
    <EditArea
      aria-label="Descripción"
      value={text}
      onSave={async (next) => {
        setText(next);
        const isSaved = await save(next);
        if (!isSaved) setText(text);
        return isSaved;
      }}
    />
  );
}
const field = () => screen.getByLabelText<HTMLTextAreaElement>("Descripción");

describe("campos que se guardan solos", () => {
  it("lo que no se ha podido guardar sigue escrito y se puede reintentar", async () => {
    const save = vi.fn<(text: string | null) => Promise<boolean>>();
    save.mockResolvedValueOnce(false).mockResolvedValue(true);
    const user = userEvent.setup();
    render(<Sheet save={save} />);
    await user.clear(field());
    await user.type(field(), "Diez minutos de texto");
    await user.tab();
    await screen.findByText("No se ha guardado.");
    expect(field().value).toBe("Diez minutos de texto");

    await user.click(screen.getByRole("button", { name: "Reintentar" }));
    await vi.waitFor(() => expect(screen.queryByText("No se ha guardado.")).toBeNull());
    expect(save.mock.calls).toEqual([["Diez minutos de texto"], ["Diez minutos de texto"]]);
    expect(field().value).toBe("Diez minutos de texto");
  });

  it("Escape descarta lo que no se guardó y deja lo que había", async () => {
    const user = userEvent.setup();
    render(<Sheet save={async () => false} />);
    await user.type(field(), " y después");
    await user.tab();
    await screen.findByText("No se ha guardado.");
    await user.click(field());
    await user.keyboard("{Escape}");
    await vi.waitFor(() => expect(screen.queryByText("No se ha guardado.")).toBeNull());
    expect(field().value).toBe("Antes");
  });

  it("un número que no vale se dice, y no se envía", async () => {
    const save = vi.fn();
    const user = userEvent.setup();
    render(<EditNumber aria-label="Horas" value={8} max={40} onSave={save} />);
    const hours = screen.getByLabelText("Horas");
    await user.clear(hours);
    await user.type(hours, "80");
    await user.tab();
    await screen.findByText("Tiene que estar entre 0 y 40.");
    expect(save).not.toHaveBeenCalled();
    await user.clear(hours);
    await user.type(hours, "7,5");
    await user.tab();
    expect(save).toHaveBeenCalledWith(7.5);
    await vi.waitFor(() => expect(screen.queryByText("Tiene que estar entre 0 y 40.")).toBeNull());
  });
});
