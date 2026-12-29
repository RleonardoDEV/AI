import type { Cell, ChartData, Column } from "@/api/schema";
import { cx } from "@/lib/cx";
import { nearDate, quantity } from "@/lib/format";
import { StatusIcon } from "@/ui/icons";
import { fill } from "./paint";

export interface Sheet {
  columns: Column[];
  rows: Cell[][];
}

/** Los mismos datos como tabla: la alternativa a cualquier gráfico. */
export function sheetOf(data: ChartData): Sheet {
  if (data.columns?.length) return { columns: data.columns, rows: data.rows ?? [] };
  const number = (key: string, label: string, unit = data.y?.unit): Column => ({
    key,
    label,
    kind: "number",
    unit: unit ?? "number",
  });
  const text = (key: string, label: string): Column => ({ key, label, kind: "text" });
  const series = data.series ?? [];
  if (data.points?.length) {
    return {
      columns: [
        text("label", "Elemento"),
        number("x", data.x?.label ?? "X", data.x?.unit),
        number("y", data.y?.label ?? "Y"),
      ],
      rows: data.points.map((point) => [{ value: point.label }, { value: point.x }, { value: point.y }]),
    };
  }
  if (data.type === "heatmap") {
    return {
      columns: [
        text("series", data.group?.label ?? "Grupo"),
        ...(data.categories ?? []).map((item) => number(item.key, item.label)),
      ],
      rows: series.map((item) => [{ value: item.label }, ...item.values.map((value) => ({ value }))]),
    };
  }
  const only = series.length === 1 ? data.y?.label : undefined;
  return {
    columns: [
      text("category", data.x?.label ?? "Grupo"),
      ...series.map((item) => number(item.key, only ?? item.label)),
    ],
    rows: (data.categories ?? []).map((item, index) => [
      { value: item.label },
      ...series.map((one) => ({ value: one.values[index] ?? null })),
    ]),
  };
}

const HEALTH_OF = { good: "GREEN", warning: "YELLOW", serious: "ORANGE", critical: "RED" } as const;

function cellText(cell: Cell, column: Column, data: ChartData): string {
  if (cell.label) return cell.label;
  const { value } = cell;
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Sí" : "No";
  if (typeof value === "number") return quantity(value, column.unit ?? "number", data.currency);
  return column.kind === "date" ? nearDate(value, data.as_of) : value;
}

/** Los nombres llevan sitio para leerse; lo demás ocupa lo justo y la tabla se desplaza. */
const width = (column: Column, place: number) =>
  column.kind === "number" ? "num" : place === 0 ? "wrap-anywhere min-w-44" : "whitespace-nowrap";

export function ChartTable({
  data,
  isFilling,
  className,
}: {
  data: ChartData;
  /** En un panel, una lista larga se desplaza por dentro: si no, estira toda su fila. */
  isFilling?: boolean | undefined;
  className?: string | undefined;
}) {
  const { columns, rows } = sheetOf(data);
  return (
    <section
      aria-label={data.title}
      // biome-ignore lint/a11y/noNoninteractiveTabindex: con el teclado también hay que poder desplazarla
      tabIndex={0}
      className={cx(isFilling ? "max-h-136 overflow-auto overscroll-x-contain" : "scroll-x", className)}
    >
      {/* Con los bordes juntos, la raya de la cabecera no la sigue al quedarse fija. */}
      <table className={cx("table", isFilling && "border-separate border-spacing-0")}>
        <thead>
          <tr>
            {columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                className={cx(
                  "align-bottom",
                  column.kind === "number" && "num [white-space:normal]",
                  isFilling && "sticky top-0 z-1 bg-surface",
                )}
              >
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: las filas no tienen otra identidad ni se reordenan
            <tr key={index}>
              {row.map((cell, place) => {
                const column = columns[place];
                if (!column) return null;
                return (
                  <td key={column.key} className={width(column, place)}>
                    {cell.tone ? (
                      <span className="inline-flex items-center gap-1.5">
                        {cell.tone in HEALTH_OF ? (
                          <StatusIcon status={HEALTH_OF[cell.tone as keyof typeof HEALTH_OF]} size={13} />
                        ) : (
                          <i
                            aria-hidden="true"
                            className="size-2.5 rounded-[3px]"
                            style={{ background: fill(cell.tone === "info" ? "s1" : cell.tone) }}
                          />
                        )}
                        {cellText(cell, column, data)}
                      </span>
                    ) : (
                      cellText(cell, column, data)
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** Con punto y coma y coma decimal: así lo abre bien Excel en español. */
export function toCsv(data: ChartData): string {
  const { columns, rows } = sheetOf(data);
  const field = (value: Cell["value"], label?: string | null) => {
    const text =
      typeof value === "number"
        ? String(value).replace(".", ",")
        : typeof value === "boolean"
          ? value
            ? "Sí"
            : "No"
          : (label ?? value ?? "");
    // Un texto que empieza como una fórmula se abriría como fórmula.
    const safe = typeof value === "string" && /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
    return /[";\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
  };
  return `\ufeff${[
    columns.map((column) => field(column.label)),
    ...rows.map((row) => row.map((cell) => field(cell.value, cell.label))),
  ]
    .map((line) => line.join(";"))
    .join("\r\n")}`;
}
