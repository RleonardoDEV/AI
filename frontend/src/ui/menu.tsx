import type { LucideIcon } from "lucide-react";
import {
  type ComponentProps,
  cloneElement,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
  useId,
  useRef,
  useState,
} from "react";
import { flushSync } from "react-dom";
import { Link } from "react-router";
import { cx } from "@/lib/cx";
import { placeByHand } from "./anchor";

const hasFocusgroup = "focusGroup" in (globalThis.HTMLElement?.prototype ?? {});
const menuRole = hasFocusgroup ? {} : { role: "menu" };
const itemRole = hasFocusgroup ? {} : { role: "menuitem" };

type TriggerProps = ComponentProps<"button">;
export type Align = "start" | "end" | "up";

interface MenuProps {
  trigger: ReactElement<TriggerProps>;
  children: ReactNode;
  align?: Align;
}

/** Menú de órdenes. El navegador lo abre, lo cierra y lo coloca; aquí solo va el teclado. */
export function Menu({ trigger, children, align = "start" }: MenuProps) {
  const id = useId();
  const popover = useRef<HTMLDivElement>(null);
  const byKeyboard = useRef(false);
  const [isOpen, setOpen] = useState(false);
  const triggerId = trigger.props.id ?? `${id}t`;
  const triggerElement = () => document.getElementById(triggerId);

  function onMenuKey(event: KeyboardEvent<HTMLDivElement>) {
    const items = [...event.currentTarget.querySelectorAll<HTMLElement>("button:not(:disabled), a")];
    const current = items.indexOf(document.activeElement as HTMLElement);
    const arrows = hasFocusgroup ? [] : ["ArrowDown", "ArrowUp"];
    if (event.key === "Tab") return popover.current?.hidePopover();
    if (current < 0 || !["Home", "End", ...arrows].includes(event.key)) return;
    event.preventDefault();
    const step = event.key === "ArrowUp" ? -1 : 1;
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? items.length - 1
          : (current + step + items.length) % items.length;
    items[next]?.focus();
  }

  return (
    <>
      {cloneElement(trigger, {
        id: triggerId,
        command: "toggle-popover",
        commandfor: id,
        "aria-haspopup": "menu",
        "aria-expanded": isOpen,
        onClick: (event) => {
          byKeyboard.current = event.detail === 0;
          trigger.props.onClick?.(event);
        },
        onKeyDown: (event) => {
          if (event.key !== "ArrowDown") return;
          event.preventDefault();
          if (isOpen) popover.current?.querySelector<HTMLElement>("button, a")?.focus();
          else event.currentTarget.click();
        },
      })}
      <div
        ref={popover}
        id={id}
        popover="auto"
        className="overlay popover"
        data-align={align}
        // El contenido se monta al abrir: una tabla con cien filas no carga cien menús.
        onBeforeToggle={(event) => {
          if (event.newState === "open") flushSync(() => setOpen(true));
        }}
        onToggle={(event) => {
          const opens = event.newState === "open";
          setOpen(opens);
          if (!opens) return;
          placeByHand(event.currentTarget, triggerElement(), align);
          if (byKeyboard.current) event.currentTarget.querySelector<HTMLElement>("button, a")?.focus();
        }}
      >
        {isOpen && (
          // biome-ignore lint/a11y/noStaticElementInteractions: el papel de menú lo pone `focusgroup`
          // biome-ignore lint/a11y/useAriaPropsSupportedByRole: por lo mismo, sí que tiene papel
          <div
            className="menu"
            focusgroup="menu nomemory"
            aria-labelledby={triggerId}
            {...menuRole}
            onKeyDown={onMenuKey}
            onClick={(event) => {
              if ((event.target as Element).closest("button, a")) popover.current?.hidePopover();
            }}
          >
            {children}
          </div>
        )}
      </div>
    </>
  );
}

interface ItemProps {
  icon?: LucideIcon | undefined;
  children: ReactNode;
  hint?: ReactNode;
  danger?: boolean;
  disabled?: boolean;
  to?: string;
  onSelect?: () => void;
}

export function MenuItem({ icon: Icon, children, hint, danger, disabled, to, onSelect }: ItemProps) {
  const inside = (
    <>
      {Icon && <Icon size={16} strokeWidth={1.75} aria-hidden="true" />}
      <span className="min-w-0 flex-1">{children}</span>
      {hint && <span className="text-ink-2 text-sm">{hint}</span>}
    </>
  );
  if (to) {
    return (
      <Link to={to} onClick={onSelect} className={cx(danger && "danger")} {...itemRole}>
        {inside}
      </Link>
    );
  }
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onSelect}
      className={cx(danger && "danger")}
      {...itemRole}
    >
      {inside}
    </button>
  );
}

/** Las opciones entre las que se elige una, con el nombre de lo que se elige. */
export function MenuChoices({ label, children }: { label: string; children: ReactNode }) {
  return (
    // biome-ignore lint/a11y/useSemanticElements: dentro de un menú, un grupo de opciones
    <div role="group" aria-label={label}>
      {children}
    </div>
  );
}

/** Opción de una lista en la que solo una está puesta. Va dentro de `MenuChoices`. */
export function MenuChoice({
  checked,
  children,
  onSelect,
}: {
  checked: boolean;
  children: ReactNode;
  onSelect: () => void;
}) {
  return (
    <button type="button" role="menuitemradio" aria-checked={checked} onClick={onSelect}>
      <span aria-hidden="true" className="w-4 text-accent">
        {checked && (
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="2">
            <title>Elegida</title>
            <path d="m2 7.5 3.2 3.2L12 3.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        )}
      </span>
      <span className="min-w-0 flex-1">{children}</span>
    </button>
  );
}

export function MenuDivider() {
  return <hr />;
}

/** Panel anclado a un botón con contenido libre: filtros, opciones, una aclaración larga. */
export function Popover({
  trigger,
  children,
  align = "start",
  label,
}: {
  trigger: ReactElement<TriggerProps>;
  children: ReactNode | ((close: () => void) => ReactNode);
  align?: Align;
  label: string;
}) {
  const id = useId();
  const panel = useRef<HTMLDialogElement>(null);
  const [isOpen, setOpen] = useState(false);
  const close = () => panel.current?.hidePopover();
  return (
    <>
      {cloneElement(trigger, {
        command: "toggle-popover",
        commandfor: id,
        "aria-expanded": isOpen,
      })}
      <dialog
        ref={panel}
        id={id}
        popover="auto"
        aria-label={label}
        className="overlay popover"
        data-align={align}
        onBeforeToggle={(event) => {
          if (event.newState === "open") flushSync(() => setOpen(true));
        }}
        onToggle={(event) => {
          const opens = event.newState === "open";
          setOpen(opens);
          if (opens) placeByHand(event.currentTarget, document.querySelector(`[commandfor="${id}"]`), align);
        }}
      >
        {isOpen && <div className="p-3">{typeof children === "function" ? children(close) : children}</div>}
      </dialog>
    </>
  );
}
