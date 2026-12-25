import { type ReactNode, useMemo, useState } from "react";
import { cx } from "@/lib/cx";
import { fold } from "@/lib/format";
import { Arrow } from "./icons";

export interface Column<T> {
  key: string;
  label: string;
  cell: (row: T) => ReactNode;
  /** Valor por el que se ordena. Sin él, la columna no se ordena. */
  sort?: (row: T) => string | number | null | undefined;
  /** Cifras: a la derecha y con todos los dígitos igual de anchos. */
  isNumber?: boolean;
  /** Ancho del contenedor a partir del cual se enseña. */
  from?: "sm" | "md" | "lg" | "xl";
  className?: string;
  /** La cabecera solo se lee en voz alta. */
  isQuiet?: boolean;
}

const FROM = {
  sm: "@max-md:hidden",
  md: "@max-2xl:hidden",
  lg: "@max-4xl:hidden",
  xl: "@max-6xl:hidden",
};

type Order = { key: string; down: boolean } | null;

function compare(a: string | number | null | undefined, b: string | number | null | undefined): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return fold(String(a)).localeCompare(fold(String(b)), "es", { numeric: true });
}

/** Tabla con cabeceras que ordenan y columnas que ceden el sitio cuando no caben. */
export function DataTable<T>({
  label,
  rows,
  columns,
  rowKey,
  initial = null,
  isOn,
  foot,
}: {
  label: string;
  rows: readonly T[];
  columns: readonly Column<T>[];
  rowKey: (row: T) => string;
  initial?: Order;
  isOn?: (row: T) => boolean;
  foot?: ReactNode;
}) {
  const [order, setOrder] = useState<Order>(initial);
  const sorted = useMemo(() => {
    const column = columns.find((item) => item.key === order?.key);
    const value = column?.sort;
    if (!value || !order) return rows;
    return [...rows].sort((a, b) => {
      const [x, y] = [value(a), value(b)];
      // Lo que no tiene dato va siempre al final, se ordene hacia donde se ordene.
      const missing = Number(x === null || x === undefined) - Number(y === null || y === undefined);
      return missing || compare(x, y) * (order.down ? -1 : 1);
    });
  }, [rows, columns, order]);

  return (
    <div className="@container">
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: con el teclado también hay que poder desplazarla */}
      <section aria-label={label} tabIndex={0} className="scroll-x">
        <table className="table">
          <thead>
            <tr>
              {columns.map((column) => {
                const isActive = order?.key === column.key;
                return (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={isActive ? (order.down ? "descending" : "ascending") : undefined}
                    className={cx(
                      column.isNumber && "num",
                      column.from && FROM[column.from],
                      column.className,
                    )}
                  >
                    {column.sort ? (
                      <button
                        type="button"
                        // En las cifras la flecha va delante: el rótulo acaba donde acaban los números.
                        className={cx(
                          "group inline-flex items-center gap-1 rounded-sm hover:text-ink",
                          column.isNumber && "flex-row-reverse",
                        )}
                        onClick={() =>
                          setOrder(
                            isActive
                              ? { key: column.key, down: !order.down }
                              : { key: column.key, down: !!column.isNumber },
                          )
                        }
                      >
                        {column.label}
                        <span className={isActive ? "" : "opacity-0 group-hover:opacity-50"}>
                          <Arrow up={isActive ? !order.down : !column.isNumber} tone="currentColor" />
                        </span>
                      </button>
                    ) : (
                      <span className={column.isQuiet ? "sr-only" : ""}>{column.label}</span>
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {sorted.map((row) => (
              <tr key={rowKey(row)} data-on={isOn?.(row) || undefined}>
                {columns.map((column) => (
                  <td
                    key={column.key}
                    className={cx(
                      column.isNumber && "num",
                      column.from && FROM[column.from],
                      column.className,
                    )}
                  >
                    {column.cell(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {foot && <tfoot>{foot}</tfoot>}
        </table>
      </section>
    </div>
  );
}
