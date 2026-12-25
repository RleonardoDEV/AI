import { type ReactNode, type RefObject, useLayoutEffect, useRef } from "react";
import { NavLink, useLocation } from "react-router";

export interface TabLink {
  to: string;
  label: ReactNode;
  end?: boolean;
  count?: number | undefined;
}

/** En el teléfono no caben todas: la activa se trae a la vista, sin mover la página. */
function useActiveInView(strip: RefObject<HTMLElement | null>, active: string) {
  // biome-ignore lint/correctness/useExhaustiveDependencies: se repite cuando cambia cuál está activa
  useLayoutEffect(() => {
    const box = strip.current;
    const tab = box?.querySelector<HTMLElement>("[aria-current=page], [aria-pressed=true]");
    if (!box || !tab || box.scrollWidth <= box.clientWidth) return;
    const [outer, inner] = [box.getBoundingClientRect(), tab.getBoundingClientRect()];
    box.scrollLeft += inner.left - outer.left - (outer.width - inner.width) / 2;
  }, [active]);
}

/** Secciones de una misma cosa, cada una con su dirección. Se desplazan si no caben. */
export function TabLinks({ label, items }: { label: string; items: readonly TabLink[] }) {
  const strip = useRef<HTMLElement>(null);
  useActiveInView(strip, useLocation().pathname);
  return (
    <nav
      ref={strip}
      aria-label={label}
      className="scroll-x -mx-1 mt-4 border-line border-b px-1 [scrollbar-width:none]"
    >
      <ul className="flex gap-1">
        {items.map((item) => (
          <li key={item.to} className="shrink-0">
            <NavLink
              to={item.to}
              end={item.end ?? false}
              className="flex min-h-control items-center gap-1.5 border-transparent border-b-2 px-2.5 text-ink-2 hover:text-ink aria-[current=page]:border-accent aria-[current=page]:font-[600] aria-[current=page]:text-ink"
            >
              {item.label}
              {item.count ? <span className="tnum text-ink-2 text-sm">{item.count}</span> : null}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export interface Tab<T extends string> {
  value: T;
  label: ReactNode;
  count?: number | undefined;
}

/** Pestañas que filtran una lista sin cambiar de pantalla. */
export function TabButtons<T extends string>({
  label,
  value,
  onChange,
  items,
}: {
  label: string;
  value: T;
  onChange: (value: T) => void;
  items: readonly Tab<T>[];
}) {
  const strip = useRef<HTMLFieldSetElement>(null);
  useActiveInView(strip, value);
  return (
    <fieldset ref={strip} className="scroll-x -mx-1 border-line border-b px-1 [scrollbar-width:none]">
      <legend className="sr-only">{label}</legend>
      <div className="flex gap-1">
        {items.map((item) => (
          <button
            key={item.value}
            type="button"
            aria-pressed={item.value === value}
            onClick={() => onChange(item.value)}
            className="flex min-h-control shrink-0 items-center gap-1.5 border-transparent border-b-2 px-2.5 text-ink-2 hover:text-ink aria-pressed:border-accent aria-pressed:font-[600] aria-pressed:text-ink"
          >
            {item.label}
            {item.count !== undefined && <span className="tnum text-ink-2 text-sm">{item.count}</span>}
          </button>
        ))}
      </div>
    </fieldset>
  );
}
