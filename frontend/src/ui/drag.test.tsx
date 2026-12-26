import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { moved } from "@/lib/moved";
import { DragHandle } from "./drag";

const NAMES = ["Uno", "Dos", "Tres", "Cuatro"];

function List({ onCancel }: { onCancel?: () => void }) {
  const [items, setItems] = useState(NAMES);
  const [dragged, setDragged] = useState<string | null>(null);
  const go = (id: string, to: number) => setItems((old) => moved(old, old.indexOf(id), to));
  return (
    <ul aria-label={dragged ? `Moviendo ${dragged}` : "Quieta"}>
      {items.map((id) => (
        <li key={id} data-item={id}>
          <DragHandle
            id={id}
            label={`Mover ${id}`}
            onDrag={(isOn) => setDragged(isOn ? id : null)}
            onOver={(other) => go(id, items.indexOf(other))}
            onStep={(step) => go(id, items.indexOf(id) + step)}
            onCancel={() => {
              setItems(NAMES);
              onCancel?.();
            }}
          />
        </li>
      ))}
    </ul>
  );
}

const order = () => screen.getAllByRole("listitem").map((item) => item.dataset.item);
const isMoving = () => screen.getByRole("list").getAttribute("aria-label") !== "Quieta";

/** Aquí nada tiene sitio en la pantalla: se dice qué hay debajo del puntero. */
function pointAt(id: string) {
  const item = screen.getByText((_, element) => element?.getAttribute("data-item") === id);
  document.elementsFromPoint = () => [item];
  act(() => void fireEvent.pointerMove(document, { pointerId: 7, pointerType: "mouse", buttons: 1 }));
}

function grab(id: string) {
  const handle = screen.getByRole("button", { name: `Mover ${id}` });
  handle.setPointerCapture = vi.fn();
  handle.hasPointerCapture = () => false;
  fireEvent.pointerDown(handle, { pointerId: 7, pointerType: "mouse", button: 0, buttons: 1 });
  return handle;
}

describe("cambiar de sitio arrastrando", () => {
  afterEach(() => vi.restoreAllMocks());

  it("sigue agarrado después del primer cambio, aunque el navegador suelte la captura", () => {
    render(<List />);
    const handle = grab("Uno");
    pointAt("Dos");
    // Al bajar, es lo arrastrado lo que se quita del documento y se vuelve a poner.
    fireEvent.lostPointerCapture(handle, { pointerId: 7 });
    pointAt("Tres");
    pointAt("Cuatro");
    expect(order()).toEqual(["Dos", "Tres", "Cuatro", "Uno"]);
    expect(isMoving()).toBe(true);
    fireEvent.pointerUp(document, { pointerId: 7 });
    expect(isMoving()).toBe(false);
    pointAt("Dos");
    expect(order()).toEqual(["Dos", "Tres", "Cuatro", "Uno"]);
  });

  it("con el asa en el margen, mira lo que hay al lado y no solo debajo", () => {
    render(<List />);
    const list = screen.getByRole("list");
    list.getBoundingClientRect = () => new DOMRect(40, 0, 300, 400);
    grab("Uno");
    const looked = vi.fn((_x: number, _y: number): Element[] => []);
    document.elementsFromPoint = looked;
    fireEvent.pointerMove(document, {
      pointerId: 7,
      pointerType: "mouse",
      buttons: 1,
      clientX: 12,
      clientY: 90,
    });
    expect(looked).toHaveBeenCalledWith(41, 90);
  });

  it("Escape lo deja como estaba, y otro dedo no cuenta", () => {
    const onCancel = vi.fn();
    render(<List onCancel={onCancel} />);
    grab("Dos");
    pointAt("Cuatro");
    fireEvent.pointerUp(document, { pointerId: 8 });
    expect(isMoving()).toBe(true);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onCancel).toHaveBeenCalledOnce();
    expect(order()).toEqual(NAMES);
    expect(isMoving()).toBe(false);
  });

  it("si el botón se soltó fuera de la ventana, no se queda pegado", () => {
    render(<List />);
    grab("Dos");
    fireEvent.pointerMove(document, { pointerId: 7, pointerType: "mouse", buttons: 0 });
    expect(isMoving()).toBe(false);
  });

  it("con las flechas", () => {
    render(<List />);
    fireEvent.keyDown(screen.getByRole("button", { name: "Mover Tres" }), { key: "ArrowUp" });
    expect(order()).toEqual(["Uno", "Tres", "Dos", "Cuatro"]);
  });
});
