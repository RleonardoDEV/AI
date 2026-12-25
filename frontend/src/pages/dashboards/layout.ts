import type { Widget } from "@/api/schema";

export const WIDTHS: readonly { value: number; label: string }[] = [
  { value: 1, label: "Un cuarto" },
  { value: 2, label: "Media fila" },
  { value: 3, label: "Tres cuartos" },
  { value: 4, label: "Toda la fila" },
];

const isFigure = (widget: Widget) => widget.spec?.type === "stat";

export interface Place {
  /** Columnas que ocupa en una rejilla de 2, 2 y 4 columnas: teléfono, tableta y escritorio. */
  small: 1 | 2;
  medium: 1 | 2;
  large: number;
}

/**
 * El ancho se elige pensando en el escritorio. En pantallas menores se reparte de nuevo:
 * lo que quedaría solo en su fila la ocupa entera, para que no haya huecos.
 */
export function placesOf(widgets: readonly Widget[]): Place[] {
  const spread = (isHalf: (widget: Widget) => boolean): (1 | 2)[] => {
    const spans: (1 | 2)[] = [];
    let open = false;
    widgets.forEach((widget, index) => {
      const next = widgets[index + 1];
      if (!isHalf(widget)) {
        spans.push(2);
        open = false;
      } else if (open) {
        spans.push(1);
        open = false;
      } else if (next && isHalf(next)) {
        spans.push(1);
        open = true;
      } else spans.push(2);
    });
    return spans;
  };
  const small = spread(isFigure);
  const medium = spread((widget) => (widget.width ?? 2) <= 2);
  return widgets.map((widget, index) => ({
    small: small[index] ?? 2,
    medium: medium[index] ?? 2,
    large: widget.width ?? 2,
  }));
}

export function moved<T>(items: readonly T[], from: number, to: number): T[] {
  const next = [...items];
  const [item] = next.splice(from, 1);
  if (item !== undefined) next.splice(Math.max(0, Math.min(to, next.length)), 0, item);
  return next;
}
