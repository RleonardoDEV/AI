import { X } from "lucide-react";
import { useEffect, useRef, useSyncExternalStore } from "react";
import { Link } from "react-router";
import { cx } from "@/lib/cx";
import { IconButton } from "./button";
import { StatusIcon } from "./icons";
import { modals } from "./modals";

interface Toast {
  id: number;
  text: string;
  isError: boolean;
  /** Atajo a algo que también está en su sitio dentro de la aplicación. */
  link?: { to: string; label: string } | undefined;
  undo?: (() => void) | undefined;
  /** Algo que solo se puede hacer desde el propio aviso. */
  action?: { label: string; run: () => void } | undefined;
  /** No se va solo: espera a que alguien decida. */
  isSticky?: boolean | undefined;
  /** Se va sin que nadie haya deshecho nada: ya se puede hacer definitivo. */
  onGone?: (() => void) | undefined;
}

const DURATION = 6000;
const NONE: readonly Toast[] = [];
let toasts: readonly Toast[] = [];
let next = 0;
const listeners = new Set<() => void>();

function update(change: readonly Toast[]) {
  toasts = change;
  for (const listener of listeners) listener();
}

/** Confirma algo que ya ha ocurrido. Un error que hay que corregir va junto a su causa. */
export function toast(text: string, options: Partial<Omit<Toast, "id" | "text">> = {}): void {
  next += 1;
  for (const old of toasts.slice(0, -2)) dismiss(old.id);
  update([...toasts, { id: next, text, isError: false, ...options }]);
}

function dismiss(id: number, isUndone = false) {
  const item = toasts.find((one) => one.id === id);
  if (!item) return;
  update(toasts.filter((one) => one !== item));
  if (isUndone) item.undo?.();
  else item.onGone?.();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/**
 * Con `isAside` se aparta del panel del copiloto, que ocupa ese lado. Con una ventana abierta no
 * sale nada: taparía sus botones y no se podría pulsar. Los avisos esperan a que se cierre, y
 * los errores salen dentro de ella (`ModalErrors`).
 */
export function Toaster({ isAside }: { isAside?: boolean }) {
  const waiting = useSyncExternalStore(subscribe, () => toasts);
  const items = modals.use().length ? NONE : waiting;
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
      className={cx(
        "fixed inset-auto end-4 bottom-4 m-0 grid w-[min(24rem,calc(100dvw-2rem))] gap-2 overflow-visible bg-transparent p-0 text-ink max-md:bottom-20",
        isAside && "md:end-[26rem]",
      )}
    >
      {items.map((item) => (
        <Item key={item.id} item={item} />
      ))}
    </section>
  );
}

/** Los errores de lo que se hace en una ventana, dentro de ella. */
export function ModalErrors() {
  const items = useSyncExternalStore(subscribe, () => toasts).filter((item) => item.isError);
  const seen = useRef(items);
  useEffect(() => {
    seen.current = items;
  });
  // Al cerrarla ya se han leído: no hace falta que salgan otra vez fuera.
  useEffect(
    () => () => {
      for (const item of seen.current) dismiss(item.id);
    },
    [],
  );
  return (
    <div role="alert" className="grid gap-2 border-line border-t bg-critical-soft px-5 py-2.5 empty:hidden">
      {items.map((item) => (
        <div key={item.id} className="flex items-center gap-2.5">
          <StatusIcon status="RED" />
          <p className="min-w-0 flex-1">{item.text}</p>
          <IconButton icon={X} label="Cerrar el aviso" size="sm" onClick={() => dismiss(item.id)} />
        </div>
      ))}
    </div>
  );
}

function Act({ onClick, children }: { onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      className="rounded-md px-2 py-1 font-[560] text-accent hover:bg-hover"
      onClick={onClick}
    >
      {children}
    </button>
  );
}

function Item({ item }: { item: Toast }) {
  const isPaused = useRef(false);
  useEffect(() => {
    if (item.isSticky) return;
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
      {item.undo && <Act onClick={() => dismiss(item.id, true)}>Deshacer</Act>}
      {item.action && <Act onClick={item.action.run}>{item.action.label}</Act>}
      {item.link && (
        <Link to={item.link.to} className="rounded-md px-2 py-1 font-[560] text-accent hover:bg-hover">
          {item.link.label}
        </Link>
      )}
      <IconButton icon={X} label="Cerrar el aviso" size="sm" onClick={() => dismiss(item.id)} />
    </div>
  );
}
