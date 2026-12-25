import { GripVertical } from "lucide-react";
import { type KeyboardEvent, type PointerEvent, useEffect, useRef, useState } from "react";
import { cx } from "@/lib/cx";

const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 };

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
}: {
  id: string;
  label: string;
  /** Empieza o termina el arrastre. */
  onDrag: (isOn: boolean) => void;
  /** Pasa por encima de otra. */
  onOver: (id: string) => void;
  onStep: (step: number) => void;
  /** Escape a medio arrastre: todo vuelve a como estaba. */
  onCancel: () => void;
  className?: string;
}) {
  const pointer = useRef<number | null>(null);
  // La última sobre la que se pasó: con tamaños distintos, cambiar de sitio haría ir y volver.
  const last = useRef<string | null>(null);
  const [isOn, setOn] = useState(false);

  function stop() {
    if (pointer.current === null) return;
    pointer.current = null;
    last.current = null;
    setOn(false);
    onDrag(false);
  }

  const cancel = useRef<() => void>(() => undefined);
  cancel.current = () => {
    stop();
    onCancel();
  };
  useEffect(() => {
    if (!isOn) return;
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      cancel.current();
    };
    addEventListener("keydown", onKey, true);
    return () => removeEventListener("keydown", onKey, true);
  }, [isOn]);

  function onPointerMove(event: PointerEvent) {
    if (pointer.current !== event.pointerId) return;
    const target = document
      .elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>("[data-item]")?.dataset.item;
    if (!target || target === id) {
      last.current = null;
    } else if (target !== last.current) {
      last.current = target;
      onOver(target);
    }
  }
  function onKeyDown(event: KeyboardEvent) {
    const step = STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    onStep(step);
  }

  return (
    <button
      type="button"
      aria-label={label}
      className={cx(
        "grid size-8 shrink-0 cursor-grab touch-none place-items-center rounded-sm text-ink-2 hover:bg-hover hover:text-ink active:cursor-grabbing",
        className,
      )}
      onKeyDown={onKeyDown}
      onPointerDown={(event) => {
        if (event.button !== 0 || pointer.current !== null) return;
        pointer.current = event.pointerId;
        event.currentTarget.setPointerCapture(event.pointerId);
        setOn(true);
        onDrag(true);
      }}
      onPointerMove={onPointerMove}
      onPointerUp={stop}
      onPointerCancel={stop}
      onLostPointerCapture={stop}
    >
      <GripVertical size={16} aria-hidden="true" />
    </button>
  );
}
