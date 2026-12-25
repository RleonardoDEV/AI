import { X } from "lucide-react";
import { useEffect, useRef, useSyncExternalStore } from "react";
import { Link } from "react-router";
import { IconButton } from "./button";
import { StatusIcon } from "./icons";

interface Toast {
  id: number;
  text: string;
  isError: boolean;
  /** Atajo a algo que también está en su sitio dentro de la aplicación. */
  link?: { to: string; label: string } | undefined;
  undo?: (() => void) | undefined;
}

const DURATION = 6000;
let toasts: readonly Toast[] = [];
let next = 0;
const listeners = new Set<() => void>();

function update(change: readonly Toast[]) {
  toasts = change;
  for (const listener of listeners) listener();
}

/** Confirma algo que ya ha ocurrido. Un error que hay que corregir va junto a su causa. */
export function toast(text: string, options: Partial<Pick<Toast, "isError" | "link" | "undo">> = {}): void {
  next += 1;
  update([...toasts.slice(-2), { id: next, text, isError: options.isError ?? false, ...options } as Toast]);
}

const dismiss = (id: number) => update(toasts.filter((item) => item.id !== id));

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function Toaster() {
  const items = useSyncExternalStore(subscribe, () => toasts);
  const region = useRef<HTMLDivElement>(null);
  const count = items.length;

  // Capa superior del navegador: por encima de todo y sin pelearse con `z-index`. Se vuelve a
  // abrir con cada aviso para quedar por delante de lo que se haya abierto después.
  useEffect(() => {
    const element = region.current;
    if (!element) return;
    if (element.matches(":popover-open")) element.hidePopover();
    if (count) element.showPopover();
  }, [count]);

  return (
    <section
      ref={region}
      popover="manual"
      aria-label="Avisos"
      aria-live="polite"
      className="fixed inset-auto end-4 bottom-4 m-0 grid w-[min(24rem,calc(100dvw-2rem))] gap-2 overflow-visible bg-transparent p-0 text-ink max-md:bottom-20"
    >
      {items.map((item) => (
        <Item key={item.id} item={item} />
      ))}
    </section>
  );
}

function Item({ item }: { item: Toast }) {
  const isPaused = useRef(false);
  useEffect(() => {
    // Con el puntero o el foco encima no se va: puede estar leyéndose.
    let left = item.isError ? DURATION * 2 : DURATION;
    const timer = setInterval(() => {
      if (!isPaused.current) left -= 500;
      if (left <= 0) dismiss(item.id);
    }, 500);
    return () => clearInterval(timer);
  }, [item]);
  const pause = (value: boolean) => () => {
    isPaused.current = value;
  };
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: solo detiene la cuenta atrás mientras se lee
    <div
      className="overlay flex items-center gap-2.5 py-1.5 ps-3.5 pe-1.5"
      onPointerEnter={pause(true)}
      onPointerLeave={pause(false)}
      onFocus={pause(true)}
      onBlur={pause(false)}
    >
      <StatusIcon status={item.isError ? "RED" : "GREEN"} />
      <p className="min-w-0 flex-1 py-1">{item.text}</p>
      {item.undo && (
        <button
          type="button"
          className="rounded-md px-2 py-1 font-[560] text-accent hover:bg-hover"
          onClick={() => {
            item.undo?.();
            dismiss(item.id);
          }}
        >
          Deshacer
        </button>
      )}
      {item.link && (
        <Link to={item.link.to} className="rounded-md px-2 py-1 font-[560] text-accent hover:bg-hover">
          {item.link.label}
        </Link>
      )}
      <IconButton icon={X} label="Cerrar el aviso" size="sm" onClick={() => dismiss(item.id)} />
    </div>
  );
}
