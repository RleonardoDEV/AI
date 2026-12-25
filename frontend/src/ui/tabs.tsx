import type { ReactNode } from "react";
import { NavLink } from "react-router";

export interface TabLink {
  to: string;
  label: ReactNode;
  end?: boolean;
  count?: number | undefined;
}

/** Secciones de una misma cosa, cada una con su dirección. Se desplazan si no caben. */
export function TabLinks({ label, items }: { label: string; items: readonly TabLink[] }) {
  return (
    <nav aria-label={label} className="scroll-x -mx-1 mt-4 border-line border-b px-1 [scrollbar-width:none]">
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
  return (
    <fieldset className="scroll-x -mx-1 border-line border-b px-1 [scrollbar-width:none]">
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
