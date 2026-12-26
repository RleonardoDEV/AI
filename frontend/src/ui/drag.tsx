import { GripVertical } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import { cx } from "@/lib/cx";

const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 };

interface Drag {
  /** Empieza o termina el arrastre. */
  onDrag: (isOn: boolean) => void;
  /** Pasa por encima de otra. */
  onOver: (id: string) => void;
  /** Escape a medio arrastre: todo vuelve a como estaba. */
  onCancel: () => void;
}

/**
 * Asa para cambiar algo de sitio: arrastrando con el ratón o el dedo, o con las flechas.
 * Cada cosa que se puede mover lleva su identificador en `data-item`.
 */
export function DragHandle({
  id,
  label,
  onDrag,
  onOver,
  onStep,
  onCancel,
  className,
}: Drag & {
  id: string;
  label: string;
  onStep: (step: number) => void;
  className?: string;
}) {
  const handle = useRef<HTMLButtonElement>(null);
  const [pointer, setPointer] = useState<number | null>(null);
  const isOn = pointer !== null;
  const now = useRef<Drag>({ onDrag, onOver, onCancel });
  now.current = { onDrag, onOver, onCancel };

  // En el documento y no en el asa: al cambiar de sitio, el navegador la quita y la vuelve a poner, y
  // con eso se pierde la captura del puntero.
  useEffect(() => {
    if (pointer === null) return;
    const till = new AbortController();
    const finish = () => {
      till.abort();
      setPointer(null);
      now.current.onDrag(false);
    };
    // La última sobre la que se pasó: con tamaños distintos, cambiar de sitio haría ir y volver.
    let last: string | null = null;
    const look = (x: number, y: number) => {
      const under = itemAt(x, y, handle.current);
      if (!under || under === id) last = null;
      else if (under !== last) {
        last = under;
        now.current.onOver(under);
      }
    };
    const scroll = edgeScroll(look, till.signal);

    const listen = { signal: till.signal };
    const isOurs = (event: PointerEvent) => event.pointerId === pointer;
    document.addEventListener(
      "pointermove",
      (event) => {
        if (!isOurs(event)) return;
        // El botón se soltó fuera de la ventana.
        if (event.pointerType === "mouse" && !event.buttons) return finish();
        // La captura mantiene el cursor y evita que se ilumine todo lo que hay debajo.
        if (!handle.current?.hasPointerCapture(pointer)) handle.current?.setPointerCapture(pointer);
        look(event.clientX, event.clientY);
        scroll(event);
      },
      listen,
    );
    document.addEventListener("pointerup", (event) => isOurs(event) && finish(), listen);
    document.addEventListener("pointercancel", (event) => isOurs(event) && finish(), listen);
    addEventListener(
      "keydown",
      (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        finish();
        now.current.onCancel();
      },
      { ...listen, capture: true },
    );
    return () => till.abort();
  }, [pointer, id]);

  function onKeyDown(event: KeyboardEvent) {
    const step = STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    onStep(step);
  }

  return (
    <button
      ref={handle}
      type="button"
      aria-label={label}
      className={cx(
        "grid size-8 shrink-0 touch-none place-items-center rounded-sm text-ink-2 hover:bg-hover hover:text-ink",
        isOn ? "cursor-grabbing" : "cursor-grab",
        className,
      )}
      onKeyDown={onKeyDown}
      onPointerDown={(event) => {
        if (event.button !== 0 || isOn) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        setPointer(event.pointerId);
        onDrag(true);
      }}
    >
      <GripVertical size={16} aria-hidden="true" />
    </button>
  );
}

/**
 * Lo que hay bajo el puntero, también si lo tapa la barra de abajo del teléfono. El asa puede estar
 * en el margen, así que al bajar en línea recta se mira lo que queda al lado, dentro de la lista.
 */
function itemAt(x: number, y: number, handle: Element | null): string | undefined {
  const list = handle?.closest("[data-item]")?.parentElement?.getBoundingClientRect();
  const across = list ? clamp(x, list.left + 1, list.right - 1) : x;
  for (const element of document.elementsFromPoint(across, clamp(y, 0, innerHeight - 1))) {
    const item = element.closest<HTMLElement>("[data-item]")?.dataset.item;
    if (item) return item;
  }
  return undefined;
}

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

// ── Página larga ─────────────────────────────────────────────────────────

/** La franja de arriba y de abajo en la que la página se desplaza sola, y lo más que corre. */
const EDGE = 72;
const PIXELS_PER_SECOND = 900;

/** Con lo arrastrado cerca del borde, la página avanza: el destino puede no caber en la pantalla. */
function edgeScroll(look: (x: number, y: number) => void, signal: AbortSignal) {
  let at: { x: number; y: number } | null = null;
  let start: number | null = null;
  let frame = 0;
  let before = 0;

  const speed = (y: number) => {
    if (y < EDGE) return -Math.min(1, (EDGE - y) / EDGE);
    return Math.max(0, Math.min(1, (y - innerHeight + EDGE) / EDGE));
  };
  function step(time: number) {
    frame = 0;
    const pace = at ? speed(at.y) : 0;
    if (!at || !pace) return;
    const old = scrollY;
    scrollBy({ top: pace * PIXELS_PER_SECOND * Math.min(0.05, (time - before) / 1000), behavior: "instant" });
    before = time;
    // Al llegar al final no queda nada que mover: se espera al siguiente movimiento.
    if (scrollY !== old) look(at.x, at.y);
    frame = requestAnimationFrame(step);
  }
  signal.addEventListener("abort", () => cancelAnimationFrame(frame));
  return (event: PointerEvent) => {
    at = { x: event.clientX, y: event.clientY };
    // Coger algo que ya está cerca del borde no mueve la página: hay que llevarlo hacia allí.
    start ??= at.y;
    const isHeading = Math.sign(at.y - start) === Math.sign(speed(at.y));
    if (frame || !speed(at.y) || !isHeading) return;
    before = performance.now();
    frame = requestAnimationFrame(step);
  };
}
