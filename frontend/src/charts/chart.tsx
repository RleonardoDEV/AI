import {
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ChartData } from "@/api/schema";
import { cx } from "@/lib/cx";
import { change, compact, quantity } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { Arrow, StatusIcon } from "@/ui/icons";
import { fill } from "./paint";
import { isDrawable, type LegendItem, type Plot, plot, type Stop } from "./plots";
import { Spark } from "./spark";
import { ChartTable } from "./table";
import { useTypeSize } from "./text";

interface ChartProps {
  data: ChartData;
  /** Ocupa el alto que le deje su contenedor en vez de tener el suyo. */
  isFilling?: boolean;
  className?: string;
}

/** Un gráfico cualquiera a partir de sus datos ya calculados. */
export function Chart({ data, isFilling, className }: ChartProps) {
  if (data.is_empty) {
    return (
      <p className={cx("py-6 text-ink-2", className)}>
        {data.notes?.[0] ?? "Todavía no hay datos para este gráfico."}
      </p>
    );
  }
  if (data.stat) return <StatFigure data={data} isFilling={isFilling} />;
  if (!isDrawable(data)) return <ChartTable data={data} isFilling={isFilling} className={className} />;
  return <Drawing data={data} isFilling={isFilling} className={className} />;
}

function useSize(box: RefObject<HTMLElement | null>): { width: number; height: number } {
  const [size, setSize] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const read = () => {
      const [width, height] = [Math.floor(element.clientWidth), Math.floor(element.clientHeight)];
      setSize((old) => (old.width === width && old.height === height ? old : { width, height }));
    };
    read();
    const observer = new ResizeObserver(read);
    observer.observe(element);
    return () => observer.disconnect();
  }, [box]);
  return size;
}

const FLEXIBLE = new Set(["bar", "line", "area", "scatter"]);

function Drawing({ data, isFilling, className }: ChartProps) {
  const box = useRef<HTMLDivElement>(null);
  const { width, height } = useSize(box);
  const { u, version } = useTypeSize();
  const [active, setActive] = useState<number | null>(null);
  const fixed = isFilling && FLEXIBLE.has(data.type) ? Math.max(height, 130 * u) : undefined;

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` cambia cuando llega la tipografía y hay que volver a medir
  const drawn = useMemo<Plot | null>(
    () => (width > 0 ? plot(data, { width, height: fixed, u }) : null),
    [data, width, fixed, u, version],
  );
  const stop = active === null ? undefined : drawn?.stops[active];
  const at = stop ? (active as number) : null;

  // Al desplazar la página el dato señalado deja de estar donde decía.
  useEffect(() => {
    if (at === null) return;
    const leave = () => setActive(null);
    addEventListener("scroll", leave, { capture: true, passive: true });
    return () => removeEventListener("scroll", leave, { capture: true });
  }, [at]);

  function point(event: PointerEvent<HTMLDivElement>) {
    const area = event.currentTarget.getBoundingClientRect();
    setActive(drawn?.locate(event.clientX - area.left, event.clientY - area.top) ?? null);
  }

  function onKeyDown(event: KeyboardEvent) {
    if (!drawn) return;
    const last = drawn.stops.length - 1;
    const row = drawn.perRow ?? 1;
    const from = at ?? 0;
    const moves: Record<string, number> = {
      ArrowRight: from + 1,
      ArrowLeft: from - 1,
      ArrowDown: from + row,
      ArrowUp: from - row,
      Home: 0,
      End: last,
    };
    if (event.key === "Escape" && at !== null) {
      event.stopPropagation();
      setActive(null);
      return;
    }
    const next = moves[event.key];
    if (next === undefined) return;
    event.preventDefault();
    if (next >= 0 && next <= last) setActive(next);
  }

  return (
    <div className={cx("min-w-0", isFilling && "flex h-full min-h-0 flex-col", className)}>
      {drawn && drawn.legend.length > 1 && <Legend items={drawn.legend} />}
      <div
        ref={box}
        // Una barra segmentada no crece: su leyenda va justo debajo, no al fondo del hueco.
        className={cx(
          "relative",
          isFilling && data.type !== "share" && "min-h-0 flex-1 overflow-y-auto overflow-x-hidden",
        )}
        style={drawn ? undefined : { minHeight: 180 * u }}
      >
        {drawn && (
          <>
            <svg
              width={width}
              height={drawn.height}
              data-plot=""
              role="img"
              aria-label={data.title}
              className="block overflow-visible forced-color-adjust-none"
            >
              {at !== null && drawn.under?.(at)}
              {drawn.marks}
              {at !== null && drawn.over?.(at)}
            </svg>
            <div
              role="slider"
              tabIndex={0}
              aria-label={`Recorrer los datos de «${data.title}»`}
              aria-valuemin={1}
              aria-valuemax={drawn.stops.length}
              aria-valuenow={(at ?? 0) + 1}
              aria-valuetext={spoken(drawn.stops[at ?? 0])}
              className="absolute inset-x-0 top-0 touch-pan-y rounded-sm"
              style={{ height: drawn.height }}
              onPointerDown={point}
              onPointerMove={point}
              onPointerLeave={(event) => event.pointerType === "mouse" && setActive(null)}
              onFocus={(event) => event.target.matches(":focus-visible") && setActive((old) => old ?? 0)}
              onBlur={() => setActive(null)}
              onKeyDown={onKeyDown}
            />
            {stop && <TipBox stop={stop} box={box} />}
          </>
        )}
      </div>
      {drawn?.after}
    </div>
  );
}

const spoken = (stop: Stop | undefined) =>
  stop && `${stop.title}: ${stop.rows.map((row) => `${row.label} ${row.value}`.trim()).join(", ")}`;

function Swatch({ item }: { item: Pick<LegendItem, "paint" | "isLine"> }) {
  return (
    <i
      aria-hidden="true"
      className={cx(
        "shrink-0 forced-color-adjust-none",
        item.isLine ? "h-0.5 w-3 rounded-full" : "size-2.5 rounded-[3px]",
      )}
      style={{ background: fill(item.paint) }}
    />
  );
}

export function Legend({ items }: { items: readonly LegendItem[] }) {
  return (
    <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-ink-2 text-xs">
      {items.map((item) => (
        <li key={item.label} data-paint={item.paint} className="flex min-w-0 items-center gap-1.5">
          <Swatch item={item} />
          <span className="truncate">{item.label}</span>
        </li>
      ))}
    </ul>
  );
}

/** Va en la capa superior del navegador: ni un panel ni una ventana la recortan. */
function TipBox({ stop, box }: { stop: Stop; box: RefObject<HTMLElement | null> }) {
  const element = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const tip = element.current;
    const area = box.current?.getBoundingClientRect();
    if (!tip || !area) return;
    if (tip.showPopover && !tip.matches(":popover-open")) tip.showPopover();
    const { width, height } = tip.getBoundingClientRect();
    const x = area.left + stop.x;
    const y = area.top + stop.y - (box.current?.scrollTop ?? 0);
    const left = x + 14 + width < innerWidth - 8 ? x + 14 : Math.max(8, x - 14 - width);
    const top = Math.max(8, Math.min(innerHeight - height - 8, y - height / 2));
    tip.style.translate = `${Math.round(left)}px ${Math.round(top)}px`;
  });
  return (
    <div ref={element} popover="manual" aria-hidden="true" className="overlay chart-tip">
      <p className="font-[600]">{stop.title}</p>
      <table>
        <tbody>
          {stop.rows.map((row) => (
            <tr key={row.label}>
              <td className="pe-4 text-ink-2">
                <span className="flex items-center gap-1.5">
                  {row.paint && <Swatch item={{ paint: row.paint, isLine: row.isLine ?? false }} />}
                  {row.label}
                </span>
              </td>
              <td className="tnum text-end font-[600]">{row.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StatFigure({ data, isFilling }: ChartProps) {
  const stat = data.stat;
  if (!stat) return null;
  const unit = data.y?.unit ?? "number";
  const text = typeof stat.delta === "number" ? change(stat.delta, unit, data.currency) : null;
  // Una variación que se queda en cero al redondear no ha ido a ninguna parte.
  const isSame = text === null || !/[1-9]/.test(text);
  const isBetter =
    !stat.direction || !stat.delta || isSame ? null : stat.delta > 0 === (stat.direction === "up");
  const full = quantity(stat.value, unit, data.currency);
  const brief = typeof stat.value === "number" ? compact(stat.value, unit, data.currency) : full;
  return (
    // En un panel, las cifras de una misma fila comparten la línea de abajo.
    <div className={cx("@container py-1", isFilling && "flex h-full flex-col justify-end")}>
      {/* Lo decide el ancho y no el texto: así las cifras de una fila se colocan todas igual. */}
      <div className="flex @min-[22rem]:flex-row flex-col @min-[22rem]:items-end justify-between gap-x-6 gap-y-2">
        <div>
          <p className="wide flex items-center gap-2 whitespace-nowrap font-[640] text-2xl">
            {/* «2.837.092 €» no cabe en medio teléfono; «2,8 M€», sí. */}
            <span className={brief === full ? undefined : "@max-[12rem]:hidden"}>{full}</span>
            {brief !== full && <span className="@min-[12rem]:hidden">{brief}</span>}
            {stat.status && stat.status !== "UNKNOWN" && (
              <StatusIcon status={stat.status} label={HEALTH[stat.status]} />
            )}
          </p>
          {text !== null && (
            <p className="mt-1 text-ink-2 text-sm">
              {!isSame && (
                <span className="me-1 inline-block">
                  <Arrow
                    up={(stat.delta ?? 0) > 0}
                    tone={isBetter === null ? "var(--ink-2)" : isBetter ? "var(--good)" : "var(--critical)"}
                  />
                </span>
              )}
              {isSame ? "sin cambios" : text} en una semana
            </p>
          )}
        </div>
        <Spark
          series={(stat.trend ?? []).map((item) => ({ value: item.value ?? null }))}
          width={150}
          height={48}
        />
      </div>
    </div>
  );
}
