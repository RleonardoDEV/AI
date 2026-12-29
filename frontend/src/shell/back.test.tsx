import { act, render, screen } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, expect, test, vi } from "vitest";
import { Dialog } from "@/ui/dialog";
import { closeWithBack } from "./back";

type Handler = (payload: { canGoBack: boolean }) => void;
const system = vi.hoisted(() => ({ handlers: new Set<unknown>() }));
vi.mock("@tauri-apps/api/app", () => ({
  onBackButtonPress: async (handler: unknown) => {
    system.handlers.add(handler);
    return { unregister: async () => system.handlers.delete(handler) };
  },
}));

/** Como Android: si nadie escucha, retrocede él. */
const back = () =>
  act(async () => {
    if (!system.handlers.size) history.back();
    for (const handler of system.handlers as Set<Handler>) handler({ canGoBack: true });
  });

function Screen({ isDirty }: { isDirty?: () => boolean }) {
  const [isOpen, setOpen] = useState(true);
  if (!isOpen) return <p>Cerrada</p>;
  return (
    <Dialog title="Nuevo proyecto" onClose={() => setOpen(false)} {...(isDirty ? { isDirty } : {})}>
      <p>Contenido</p>
    </Dialog>
  );
}

const retreat = vi.spyOn(history, "back").mockImplementation(() => undefined);
closeWithBack();
beforeEach(() => retreat.mockClear());

test("con una ventana abierta la cierra, y después vuelve a retroceder", async () => {
  await act(async () => render(<Screen />));
  await back();
  expect(await screen.findByText("Cerrada")).toBeTruthy();
  expect(retreat).not.toHaveBeenCalled();

  await back();
  expect(retreat).toHaveBeenCalledOnce();
  expect(system.handlers.size).toBe(0);
});

test("si hay algo sin guardar, pregunta y no cierra", async () => {
  await act(async () => render(<Screen isDirty={() => true} />));
  await back();
  expect(screen.getByText("Hay cambios sin guardar.")).toBeTruthy();
  expect(screen.getByText("Contenido")).toBeTruthy();
  expect(retreat).not.toHaveBeenCalled();
});
