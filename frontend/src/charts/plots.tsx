// De los datos de un gráfico a su dibujo. Un solo eje de valores, barras finas que nacen
// de una base recta, rejilla discreta y cifras escritas donde caben. El color identifica;
// el texto nunca lo lleva. La geometría es la de los informes (`backend/app/reports/plot.py`).
import type { ReactNode } from "react";
import type { Category, ChartData, Series } from "@/api/schema";
import { quantity } from "@/lib/format";
import { categoryPaint, fill, heatPaint, inkOn, type Paint, partPaint, seriesPaint } from "./paint";
import { between, linear, type Scale, spread, tickText, valueScale, valueText } from "./scale";
import { shorten, textWidth } from "./text";

export interface Frame {
  width: number;
  /** Alto disponible, si lo fija quien lo enseña. */
  height?: number | undefined;
  /** Tamaño de la letra respecto al normal. */
  u: number;
}

export interface TipRow {
  label: string;
  value: string;
  paint?: Paint | undefined;
  isLine?: boolean;
}

/** Cada dato que se puede señalar, con el ratón, el dedo o el teclado. */
export interface Stop {
  x: number;
  y: number;
  title: string;
  rows: TipRow[];
}

export interface LegendItem {
  label: string;
  paint: Paint;
  isLine?: boolean;
}

export interface Plot {
  height: number;
  legend: LegendItem[];
  marks: ReactNode;
  under?: (index: number) => ReactNode;
  over?: (index: number) => ReactNode;
  stops: Stop[];
  locate: (x: number, y: number) => number;
  /** Datos por fila cuando se recorre en las dos direcciones. */
  perRow?: number;
  /** Texto que acompaña al dibujo por debajo. */
  after?: ReactNode;
}

const MAX_BAR = 24;
const GAP = 2;

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));
const known = (series: readonly Series[]) =>
  series.flatMap((item) => item.values.filter((value) => value !== null));

// ── Piezas ───────────────────────────────────────────────────────────────────
export function Text({
  x,
  y,
  children,
  anchor = "start",
  color = "var(--ink-2)",
  isStrong,
  isFigures,
  size = 0.75,
  halo,
}: {
  x: number;
  y: number;
  children: ReactNode;
  anchor?: "start" | "middle" | "end";
  color?: string;
  isStrong?: boolean;
  isFigures?: boolean;
  size?: number;
  halo?: boolean;
}) {
  return (
    <text
      x={x}
      y={y}
      textAnchor={anchor}
      fill={color}
      fontSize={`${size}rem`}
      fontWeight={isStrong ? 600 : 400}
      className={isFigures ? "tnum" : undefined}
      {...(halo && {
        stroke: "var(--surface)",
        strokeWidth: 4,
        strokeLinejoin: "round" as const,
        paintOrder: "stroke",
      })}
    >
      {children}
    </text>
  );
}

type End = "top" | "bottom" | "left" | "right" | "none";

/** Barra redondeada solo por el extremo del dato; la base queda recta. */
function Bar({
  x,
  y,
  w,
  h,
  paint,
  end,
}: {
  x: number;
  y: number;
  w: number;
  h: number;
  paint: Paint;
  end: End;
}) {
  if (w <= 0 || h <= 0) return null;
  const isAcross = end === "left" || end === "right";
  const r = end === "none" ? 0 : Math.min(4, isAcross ? w : w / 2, isAcross ? h / 2 : h);
  const [tl, tr, br, bl] = {
    top: [r, r, 0, 0],
    bottom: [0, 0, r, r],
    right: [0, r, r, 0],
    left: [r, 0, 0, r],
    none: [0, 0, 0, 0],
  }[end] as [number, number, number, number];
  return (
    <path
      fill={fill(paint)}
      d={
        `M${x + tl} ${y}H${x + w - tr}${tr ? `a${tr} ${tr} 0 0 1 ${tr} ${tr}` : ""}` +
        `V${y + h - br}${br ? `a${br} ${br} 0 0 1 ${-br} ${br}` : ""}` +
        `H${x + bl}${bl ? `a${bl} ${bl} 0 0 1 ${-bl} ${-bl}` : ""}` +
        `V${y + tl}${tl ? `a${tl} ${tl} 0 0 1 ${tl} ${-tl}` : ""}Z`
      }
    />
  );
}

export function Dot({ x, y, paint, r = 4 }: { x: number; y: number; paint: Paint; r?: number }) {
  return <circle cx={x} cy={y} r={r + 1} fill={fill(paint)} stroke="var(--surface)" strokeWidth="2" />;
}

function axisWidth(ticks: readonly number[], unit: string | null | undefined, currency: string, u: number) {
  const widest = Math.max(
    ...ticks.map((tick) => textWidth(tickText(tick, unit, currency), { size: 12 * u, isFigures: true })),
  );
  return widest + 10 * u;
}

export function Grid({
  scale,
  left,
  right,
  unit,
  currency,
  u,
}: {
  scale: Scale;
  left: number;
  right: number;
  unit?: string | null | undefined;
  currency: string;
  u: number;
}) {
  return scale.ticks.map((tick) => {
    const y = scale(tick);
    return (
      <g key={tick}>
        <line
          x1={left}
          x2={right}
          y1={y}
          y2={y}
          stroke={tick === 0 ? "var(--line-2)" : "var(--line)"}
          shapeRendering="crispEdges"
        />
        <Text x={left - 8 * u} y={y + 4 * u} anchor="end" isFigures>
          {tickText(tick, unit, currency)}
        </Text>
      </g>
    );
  });
}

/** Rótulos del eje horizontal: todos si caben; si no, uno de cada tantos. */
function XLabels({
  categories,
  centers,
  band,
  y,
  width,
  u,
}: {
  categories: readonly Category[];
  centers: readonly number[];
  band: number;
  y: number;
  width: number;
  u: number;
}) {
  if (!categories.length) return null;
  const size = 12 * u;
  const widest = Math.max(...categories.map((item) => textWidth(item.label, { size })));
  const isTime = Boolean(categories[0]?.date);
  const span = (centers.at(-1) ?? 0) - (centers[0] ?? 0) + band;
  if (!isTime && categories.length * 40 * u <= span + 40 * u) {
    // Nombres: se recortan antes que saltarse alguno.
    return categories.map((item, index) => (
      <Text key={item.key} x={centers[index] ?? 0} y={y} anchor="middle">
        {shorten(item.label, band - 6, { size })}
      </Text>
    ));
  }
  const last = categories.length - 1;
  // El último se mete hacia dentro para no salirse, y el anterior tiene que dejarle sitio.
  const shift = Math.max(0, widest / 2 - (width - (centers[last] ?? 0)));
  const step = isTime && band ? Math.max(1, Math.ceil((widest + shift + 14 * u) / band)) : 1;
  // Las fechas, a intervalos iguales y contando desde el final: lo más reciente es lo que más
  // importa. Los nombres no llevan orden que respetar: van los que quepan.
  const order = categories.map((_, index) => (isTime ? last - index : index));
  const taken: [number, number][] = [];
  return order.map((index, turn) => {
    const item = categories[index];
    if (!item || turn % step) return null;
    const half = textWidth(item.label, { size }) / 2;
    const x = clamp(centers[index] ?? 0, half, width - half);
    const [from, to] = [x - half - 5 * u, x + half + 5 * u];
    if (taken.some(([start, end]) => from < end && to > start)) return null;
    taken.push([from, to]);
    return (
      <Text key={item.key} x={x} y={y} anchor="middle">
        {item.label}
      </Text>
    );
  });
}

function References({
  data,
  scale,
  left,
  right,
  u,
}: {
  data: ChartData;
  scale: Scale;
  left: number;
  right: number;
  u: number;
}) {
  return levelsOf(data, scale).map((item) => {
    const y = scale(item.value);
    return (
      <g key={`${item.label}${item.value}`}>
        <line
          x1={left}
          x2={right}
          y1={y}
          y2={y}
          stroke="var(--ink-2)"
          strokeWidth="1.5"
          strokeDasharray="4 3"
        />
        <Text x={right} y={y - 5 * u} anchor="end" size={0.6875} halo>
          {item.label}
        </Text>
      </g>
    );
  });
}

const levelsOf = (data: ChartData, scale: Scale) =>
  (data.references ?? []).filter(
    (item) => (item.axis ?? "y") === "y" && item.value >= scale.low && item.value <= scale.high,
  );

/**
 * A qué altura se escribe el último valor: sobre su punto, o debajo si ahí lo tacha un objetivo.
 * El valor ocupa 9 de alto; cada línea, además del trazo, los 14 de encima, donde va su rótulo.
 */
export function valueHeight(y: number, lines: readonly number[], bottom: number, u = 1): number {
  const isFree = (at: number) => lines.every((line) => line + 2 * u < at - 9 * u || line - 14 * u > at);
  const [above, below] = [y - 11 * u, y + 19 * u];
  return !isFree(above) && isFree(below) && below <= bottom - 2 * u ? below : above;
}

interface Rule {
  label: string;
  value: number;
  row: number;
}
const RULE = { size: 0.6875, row: 15 };

/**
 * Momentos señalados sobre el eje horizontal. En un eje de categorías su valor es la posición:
 * 2,5 cae a medio camino entre la tercera y la cuarta. Si dos rótulos chocan, uno sube de fila.
 */
function rulesOf(data: ChartData, place: (value: number) => number, width: number, u: number): Rule[] {
  const ends: number[] = [];
  return (data.references ?? [])
    .filter((item) => item.axis === "x")
    .sort((a, b) => a.value - b.value)
    .map(({ label, value }) => {
      const half = textWidth(label, { size: 16 * RULE.size * u }) / 2 + 5 * u;
      const x = clamp(place(value), half, width - half);
      const free = ends.findIndex((end) => end <= x - half);
      const row = free < 0 ? ends.length : free;
      ends[row] = x + half;
      return { label, value, row };
    });
}

const roomFor = (rules: readonly Rule[]) =>
  rules.length ? (Math.max(...rules.map((rule) => rule.row)) + 1) * RULE.row + 4 : 0;

function Rules({
  rules,
  place,
  bottom,
  width,
  u,
}: {
  rules: readonly Rule[];
  place: (value: number) => number;
  bottom: number;
  width: number;
  u: number;
}) {
  return rules.map((rule) => {
    const x = place(rule.value);
    const half = textWidth(rule.label, { size: 16 * RULE.size * u }) / 2;
    const y = (11 + rule.row * RULE.row) * u;
    return (
      <g key={`${rule.label}${rule.value}`}>
        <line
          x1={x}
          x2={x}
          y1={y + 4 * u}
          y2={bottom}
          stroke="var(--ink)"
          strokeWidth="1.5"
          strokeDasharray="4 3"
        />
        <Text x={clamp(x, half, width - half)} y={y} anchor="middle" size={RULE.size} color="var(--ink)" halo>
          {rule.label}
        </Text>
      </g>
    );
  });
}

/** La línea de objetivo debe verse, salvo que aplaste los datos. */
function withReferences(values: number[], data: ChartData): number[] {
  const top = Math.max(0, ...values.map(Math.abs));
  const wanted = (data.references ?? [])
    .filter((item) => (item.axis ?? "y") === "y" && (item.is_key || Math.abs(item.value) <= 2.5 * top))
    .map((item) => item.value);
  return [...values, ...wanted];
}

interface Part {
  series: number;
  from: number;
  to: number;
}

/** Los tramos apilados de una categoría, con los negativos hacia abajo. */
function stackAt(series: readonly Series[], index: number): Part[] {
  let up = 0;
  let down = 0;
  const parts: Part[] = [];
  series.forEach((item, position) => {
    const value = item.values[index] ?? 0;
    if (value > 0) {
      parts.push({ series: position, from: up, to: up + value });
      up += value;
    } else if (value < 0) {
      parts.push({ series: position, from: down, to: down + value });
      down += value;
    }
  });
  return parts;
}

function legendOf(data: ChartData, paints: readonly Paint[], isLine = false): LegendItem[] {
  if ((data.series ?? []).length < 2) return [];
  return (data.series ?? []).map((item, index) => ({
    label: item.label,
    paint: paints[index] ?? "s1",
    isLine,
  }));
}

/** Los valores de una categoría, serie a serie. En lo apilado se añade el total. */
function rowsAt(data: ChartData, index: number, paints: readonly Paint[], isLine = false): TipRow[] {
  const series = data.series ?? [];
  const unit = data.y?.unit ?? "number";
  const text = (value: number) => quantity(value, unit, data.currency);
  if (series.length === 1) {
    const value = series[0]?.values[index];
    return [{ label: data.y?.label ?? series[0]?.label ?? "", value: quantity(value, unit, data.currency) }];
  }
  const rows: TipRow[] = [];
  let total = 0;
  series.forEach((item, position) => {
    const value = item.values[index];
    if (value === null || value === undefined || (data.stacked && value === 0)) return;
    total += value;
    rows.push({ label: item.label, value: text(value), paint: paints[position], isLine });
  });
  if (!rows.length) return [{ label: "", value: "sin datos" }];
  if (data.stacked && rows.length > 1) rows.push({ label: "Total", value: text(total) });
  return rows;
}

// ── Barras ───────────────────────────────────────────────────────────────────
function columns(data: ChartData, { width, height, u }: Frame): Plot {
  const series = data.series ?? [];
  const categories = data.categories ?? [];
  const currency = data.currency ?? "EUR";
  const unit = data.y?.unit;
  const paints = series.map(seriesPaint);
  const count = categories.length;
  const isWide = width > 400 * u;
  const isLabelled = series.length === 1 && count <= (isWide ? 10 : 6);
  const total = height ?? (isWide ? 236 : 212) * u;
  const bottom = total - 24 * u;
  const stacks = data.stacked ? categories.map((_, index) => stackAt(series, index)) : null;
  const values = stacks ? stacks.flat().flatMap((part) => [part.from, part.to]) : known(series);
  // Con un margen aproximado basta para saber cuántas filas de rótulos hacen falta.
  const guess = (width - 40 * u) / Math.max(count, 1);
  const rules = rulesOf(data, (value) => 40 * u + guess * (value + 0.5), width, u);
  const y = valueScale(withReferences(values, data), bottom, ((isLabelled ? 20 : 8) + roomFor(rules)) * u, {
    isFromZero: true,
    unit: unit ?? null,
    count: total < 180 * u ? 3 : 4,
  });
  const left = axisWidth(y.ticks, unit, currency, u);
  const band = (width - left) / Math.max(count, 1);
  const place = (value: number) => left + band * (value + 0.5);
  const centers = categories.map((_, index) => place(index));
  const base = y(0);
  const tops = categories.map((_, index) => {
    const edges = stacks
      ? (stacks[index] ?? []).map((part) => part.to)
      : series.map((s) => s.values[index] ?? 0);
    return y(Math.max(0, ...edges));
  });

  const bars: ReactNode[] = [];
  if (stacks) {
    const thick = Math.min(MAX_BAR * u, band * 0.66);
    stacks.forEach((stack, index) => {
      stack.forEach((part, place) => {
        const isLast = place === stack.length - 1;
        const [y1, y2] = [y(part.from), y(part.to)];
        const h = Math.abs(y1 - y2) - (isLast ? 0 : GAP);
        if (h <= 0.4) return;
        bars.push(
          <Bar
            key={`${categories[index]?.key}-${part.series}`}
            x={(centers[index] ?? 0) - thick / 2}
            y={Math.min(y1, y2) + (isLast ? 0 : GAP)}
            w={thick}
            h={h}
            paint={paints[part.series] ?? "s1"}
            end={isLast ? (part.to > 0 ? "top" : "bottom") : "none"}
          />,
        );
      });
    });
  } else {
    const many = series.length;
    const thick = Math.min(MAX_BAR * u, (band * 0.74 - GAP * (many - 1)) / many);
    const start = -(thick * many + GAP * (many - 1)) / 2;
    series.forEach((item, position) => {
      item.values.forEach((value, index) => {
        if (!value) return;
        const center = centers[index] ?? 0;
        const at = y(value);
        bars.push(
          <Bar
            key={`${categories[index]?.key}-${item.key}`}
            x={center + start + position * (thick + GAP)}
            y={Math.min(at, base)}
            w={thick}
            h={Math.abs(base - at)}
            paint={categoryPaint(categories[index], paints[position] ?? "s1")}
            end={value > 0 ? "top" : "bottom"}
          />,
        );
        if (isLabelled) {
          bars.push(
            <Text
              key={`${categories[index]?.key}-t`}
              x={center}
              y={value > 0 ? at - 5 * u : at + 13 * u}
              anchor="middle"
              color="var(--ink)"
              isStrong
            >
              {valueText(value, unit, currency)}
            </Text>,
          );
        }
      });
    });
  }

  return {
    height: total,
    legend: legendOf(data, paints),
    marks: (
      <>
        <Grid scale={y} left={left} right={width} unit={unit} currency={currency} u={u} />
        {bars}
        <Rules rules={rules} place={place} bottom={bottom} width={width} u={u} />
        <References data={data} scale={y} left={left} right={width} u={u} />
        <XLabels
          categories={categories}
          centers={centers}
          band={band}
          y={bottom + 18 * u}
          width={width}
          u={u}
        />
      </>
    ),
    under: (index) => (
      <rect x={left + band * index} y={2} width={band} height={bottom - 2} rx="4" fill="var(--hover)" />
    ),
    stops: categories.map((item, index) => ({
      x: centers[index] ?? 0,
      y: tops[index] ?? base,
      title: item.label,
      rows: rowsAt(data, index, paints),
    })),
    locate: (x) => clamp(Math.floor((x - left) / band), 0, count - 1),
  };
}

function rows(data: ChartData, { width, u }: Frame): Plot {
  const series = data.series ?? [];
  const categories = data.categories ?? [];
  const currency = data.currency ?? "EUR";
  const unit = data.y?.unit;
  const size = 12 * u;
  const paints = series.map(seriesPaint);
  const many = data.stacked ? 1 : series.length;
  const thick = ({ 1: 18, 2: 12, 3: 9 }[many] ?? 7) * u;
  const row = thick * many + GAP * (many - 1) + 12 * u;
  const limit = width * (width > 400 * u ? 0.36 : 0.42);
  const names = categories.map((item) => shorten(item.label, limit, { size }));
  const left = Math.max(0, ...names.map((name) => textWidth(name, { size }))) + 10 * u;
  const stacks = data.stacked ? categories.map((_, index) => stackAt(series, index)) : null;
  const values = stacks ? stacks.flat().flatMap((part) => [part.from, part.to]) : known(series);
  const totals = categories.map((_, index) =>
    series.reduce((sum, item) => sum + (item.values[index] ?? 0), 0),
  );
  const texts = (stacks ? totals : values).map((value) => valueText(value, unit, currency));
  const room = Math.max(0, ...texts.map((text) => textWidth(text, { size, isStrong: true }))) + 8 * u;
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  // Con cada barra rotulada, el eje sobra.
  const x = linear(low, low === high ? 1 : high, left + (low < 0 ? room : 0), width - room);
  const base = x(0);
  const bottom = names.length * row;

  const marks: ReactNode[] = [];
  const ends: number[] = [];
  names.forEach((name, index) => {
    const y = index * row + 4 * u;
    const middle = y + (row - 12 * u) / 2;
    const key = categories[index]?.key ?? index;
    marks.push(
      <Text key={`${key}-n`} x={left - 10 * u} y={middle + 4 * u} anchor="end" color="var(--ink)">
        {name}
      </Text>,
    );
    if (stacks) {
      const stack = stacks[index] ?? [];
      stack.forEach((part, place) => {
        const isLast = place === stack.length - 1;
        const [from, to] = [Math.min(x(part.from), x(part.to)), Math.max(x(part.from), x(part.to))];
        marks.push(
          <Bar
            key={`${key}-${part.series}`}
            x={from}
            y={y}
            w={to - from - (isLast ? 0 : GAP)}
            h={thick}
            paint={paints[part.series] ?? "s1"}
            end={isLast && part.to > 0 ? "right" : "none"}
          />,
        );
      });
      const end = Math.max(base, ...stack.map((part) => x(part.to)));
      ends.push(end);
      marks.push(
        <Text key={`${key}-t`} x={end + 6 * u} y={middle + 4 * u} color="var(--ink)" isStrong>
          {texts[index]}
        </Text>,
      );
      return;
    }
    const isBlank = series.every((item) => typeof item.values[index] !== "number");
    if (isBlank) {
      marks.push(
        <Text key={`${key}-e`} x={base + 6 * u} y={middle + 4 * u}>
          sin datos
        </Text>,
      );
    }
    ends.push(Math.max(base, ...series.map((item) => x(item.values[index] ?? 0))));
    series.forEach((item, position) => {
      const value = item.values[index];
      if (typeof value !== "number") return;
      const at = y + position * (thick + GAP);
      const end = x(value);
      marks.push(
        <g key={`${key}-${item.key}`}>
          <Bar
            x={Math.min(end, base)}
            y={at}
            w={Math.abs(end - base)}
            h={thick}
            paint={categoryPaint(categories[index], paints[position] ?? "s1")}
            end={value > 0 ? "right" : "left"}
          />
          <Text
            x={end + (value >= 0 ? 6 : -6) * u}
            y={at + thick / 2 + (many < 3 ? 4 : 3.4) * u}
            anchor={value >= 0 ? "start" : "end"}
            color="var(--ink)"
            size={many < 3 ? 0.75 : 0.625}
            isStrong={many === 1}
          >
            {valueText(value, unit, currency)}
          </Text>
        </g>,
      );
    });
  });

  return {
    height: bottom + 4,
    legend: legendOf(data, paints),
    marks: (
      <>
        {marks}
        <line x1={base} x2={base} y1={0} y2={bottom} stroke="var(--line-2)" shapeRendering="crispEdges" />
      </>
    ),
    under: (index) => (
      <rect x={0} y={index * row - 2 * u} width={width} height={row} rx="4" fill="var(--hover)" />
    ),
    stops: categories.map((item, index) => ({
      x: ends[index] ?? base,
      y: index * row + row / 2,
      title: item.label,
      rows: rowsAt(data, index, paints),
    })),
    locate: (_, y) => clamp(Math.floor((y + 2 * u) / row), 0, names.length - 1),
  };
}

// ── Líneas y áreas ───────────────────────────────────────────────────────────
type Point = [x: number, y: number];

/** Tramos seguidos: donde falta un dato la línea se corta, no se inventa. */
function runs(points: readonly [number, number | null][]): Point[][] {
  const result: Point[][] = [[]];
  for (const [x, y] of points) {
    if (y === null) result.push([]);
    else result.at(-1)?.push([x, y]);
  }
  return result.filter((run) => run.length);
}

export const pathOf = (points: readonly Point[]) =>
  points.map(([x, y], index) => `${index ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");

function lastOf(series: Series): [index: number, value: number | null] {
  for (let index = series.values.length - 1; index >= 0; index--) {
    const value = series.values[index];
    if (typeof value === "number") return [index, value];
  }
  return [0, null];
}

interface EndLabel {
  x: number;
  y: number;
  at: number;
  text: string;
}

/** Nombre de cada serie junto a su último punto, o nada si no caben sin pisarse. */
function endLabels(ends: Omit<EndLabel, "at">[], top: number, bottom: number, u: number): EndLabel[] | null {
  if (ends.length > 5) return null;
  const placed: EndLabel[] = [];
  for (const end of [...ends].sort((a, b) => a.y - b.y)) {
    const above = placed.at(-1);
    placed.push({ ...end, at: Math.max(end.y, above ? above.at + 15 * u : top) });
  }
  const last = placed.at(-1);
  if (last && last.at > bottom) return null;
  return placed.some((item) => Math.abs(item.at - item.y) > 12 * u) ? null : placed;
}

function lines(data: ChartData, { width, height, u }: Frame): Plot {
  const series = data.series ?? [];
  const categories = data.categories ?? [];
  const currency = data.currency ?? "EUR";
  const unit = data.y?.unit;
  const size = 12 * u;
  const isArea = data.type === "area";
  const isStacked = Boolean(data.stacked) && isArea && series.length > 1;
  // El gris de los rellenos se pierde en una línea fina: ahí se usa uno más oscuro.
  const paints = series.map(seriesPaint).map((paint) => (paint === "muted" && !isArea ? "field" : paint));
  const count = categories.length;
  const isWide = width > 400 * u;
  const total = height ?? (isWide ? 240 : 200) * u;
  const bottom = total - 24 * u;
  // Con una sola línea se rotula su último valor, encima del punto.
  const rules = rulesOf(data, between(spread(categories, 40 * u, width - 8 * u)), width, u);
  const top = ((series.length === 1 ? 24 : 10) + roomFor(rules)) * u;
  const layers = isStacked
    ? series.map((_, k) =>
        categories.map((_, index) =>
          series.slice(0, k + 1).reduce((sum, item) => sum + (item.values[index] ?? 0), 0),
        ),
      )
    : null;
  const y = valueScale(withReferences(layers ? layers.flat() : known(series), data), bottom, top, {
    isFromZero: isArea,
    unit: unit ?? null,
    count: total < 180 * u ? 3 : 4,
  });
  const left = axisWidth(y.ticks, unit, currency, u);
  const place = (right: number) => {
    const band = (right - left) / Math.max(count - 1, 1);
    return { band, xs: spread(categories, left, right) };
  };

  const half = categories.length ? textWidth(categories.at(-1)?.label ?? "", { size }) / 2 : 0;
  let right = width - Math.max(8 * u, half);
  let named: EndLabel[] | null = null;
  if (series.length > 1 && !isStacked) {
    const room = Math.max(...series.map((item) => textWidth(item.label, { size }))) + 14 * u;
    if (room <= (isWide ? 150 : 90) * u) {
      const { xs } = place(width - room);
      const ends = series.flatMap((item) => {
        const [index, value] = lastOf(item);
        return value === null ? [] : [{ x: xs[index] ?? 0, y: y(value), text: item.label }];
      });
      named = endLabels(ends, 14 * u, bottom, u);
      if (named) right = width - room;
    }
  }
  const { band, xs } = place(right);
  const base = y(Math.max(y.low, 0));

  const marks: ReactNode[] = [];
  if (layers) {
    let floor = categories.map(() => base);
    layers.forEach((layer, k) => {
      const ceiling = layer.map((value) => y(value));
      const outline: Point[] = [
        ...xs.map((x, index): Point => [x, ceiling[index] ?? base]),
        ...xs.map((x, index): Point => [x, floor[index] ?? base]).reverse(),
      ];
      marks.push(
        <g key={series[k]?.key}>
          <path d={`${pathOf(outline)}Z`} fill={fill(paints[k] ?? "s1")} />
          <path
            d={pathOf(xs.map((x, index): Point => [x, ceiling[index] ?? base]))}
            fill="none"
            stroke="var(--surface)"
            strokeWidth="2"
          />
        </g>,
      );
      floor = ceiling;
    });
  } else {
    series.forEach((item, k) => {
      const paint = paints[k] ?? "s1";
      const points = xs.map((x, index): [number, number | null] => {
        const value = item.values[index];
        return [x, typeof value === "number" ? y(value) : null];
      });
      const [index, value] = lastOf(item);
      marks.push(
        <g key={item.key}>
          {runs(points).map((run) => {
            const [first, end] = [run[0] as Point, run.at(-1) as Point];
            if (run.length === 1)
              return <Dot key={first[0]} x={first[0]} y={first[1]} paint={paint} r={2.5} />;
            return (
              <g key={first[0]}>
                {isArea && (
                  <path
                    d={`${pathOf(run)}L${end[0]} ${base}L${first[0]} ${base}Z`}
                    fill={fill(paint)}
                    opacity="0.12"
                  />
                )}
                <path
                  d={pathOf(run)}
                  fill="none"
                  stroke={fill(paint)}
                  strokeWidth="2"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              </g>
            );
          })}
          {value !== null && <Dot x={xs[index] ?? 0} y={y(value)} paint={paint} />}
          {value !== null && series.length === 1 && (
            <Text
              x={Math.min(
                xs[index] ?? 0,
                width - textWidth(valueText(value, unit, currency), { size, isStrong: true }) / 2,
              )}
              y={valueHeight(
                y(value),
                levelsOf(data, y).map((level) => y(level.value)),
                bottom,
                u,
              )}
              anchor="middle"
              color="var(--ink)"
              isStrong
              halo
            >
              {valueText(value, unit, currency)}
            </Text>
          )}
        </g>,
      );
    });
  }

  const heightAt = (index: number) => {
    const values = layers
      ? [layers.at(-1)?.[index] ?? 0]
      : series.map((item) => item.values[index]).filter((value) => typeof value === "number");
    return values.length ? y(Math.max(...values)) : (top + bottom) / 2;
  };

  return {
    height: total,
    legend: named ? [] : legendOf(data, paints, !isArea),
    marks: (
      <>
        <Grid scale={y} left={left} right={right} unit={unit} currency={currency} u={u} />
        {marks}
        {named?.map((item) => (
          <Text key={item.text} x={item.x + 9 * u} y={item.at + 4 * u} color="var(--ink)" halo>
            {item.text}
          </Text>
        ))}
        <Rules rules={rules} place={between(xs)} bottom={bottom} width={right} u={u} />
        <References data={data} scale={y} left={left} right={right} u={u} />
        <XLabels categories={categories} centers={xs} band={band} y={bottom + 18 * u} width={width} u={u} />
      </>
    ),
    under: (index) => (
      <line
        x1={xs[index]}
        x2={xs[index]}
        y1={4}
        y2={bottom}
        stroke="var(--ink-2)"
        shapeRendering="crispEdges"
      />
    ),
    over: (index) =>
      layers
        ? layers.map((layer, k) => (
            <Dot
              key={series[k]?.key}
              x={xs[index] ?? 0}
              y={y(layer[index] ?? 0)}
              paint={paints[k] ?? "s1"}
              r={3}
            />
          ))
        : series.map((item, k) => {
            const value = item.values[index];
            if (typeof value !== "number") return null;
            return <Dot key={item.key} x={xs[index] ?? 0} y={y(value)} paint={paints[k] ?? "s1"} />;
          }),
    stops: categories.map((item, index) => ({
      x: xs[index] ?? 0,
      y: heightAt(index),
      title: item.label,
      rows: rowsAt(data, index, paints, !isArea),
    })),
    locate: (x) =>
      xs.reduce((best, at, index) => (Math.abs(at - x) < Math.abs((xs[best] ?? 0) - x) ? index : best), 0),
  };
}

// ── Partes de un todo ────────────────────────────────────────────────────────
function share(data: ChartData, { width, u }: Frame): Plot {
  const unit = data.y?.unit;
  const currency = data.currency ?? "EUR";
  const values = data.series?.[0]?.values ?? [];
  const parts = (data.categories ?? []).flatMap((category, index) => {
    const value = values[index] ?? 0;
    return value ? [{ category, value, paint: partPaint(category, index) }] : [];
  });
  const total = parts.reduce((sum, part) => sum + part.value, 0) || 1;
  const usable = width - GAP * Math.max(parts.length - 1, 0);
  const height = 30 * u;
  const size = 12 * u;
  let x = 0;
  const placed = parts.map((part, index) => {
    const w = (usable * part.value) / total;
    const box = { ...part, x, w, percent: Math.round((100 * part.value) / total) };
    x += w + GAP;
    return { ...box, isFirst: index === 0, isLast: index === parts.length - 1 };
  });
  const shape = (part: (typeof placed)[number]) => {
    const r = Math.min(5, part.w / 2);
    const [a, b] = [part.isFirst ? r : 0, part.isLast ? r : 0];
    const { x: from, w } = part;
    return (
      `M${from + a} 0H${from + w - b}q${b} 0 ${b} ${b}V${height - b}q0 ${b} ${-b} ${b}` +
      `H${from + a}q${-a} 0 ${-a} ${-a}V${a}q0 ${-a} ${a} ${-a}Z`
    );
  };
  return {
    height,
    legend: [],
    marks: placed.map((part) => {
      const text = `${part.percent}\u00a0%`;
      return (
        <g key={part.category.key}>
          <path d={shape(part)} fill={fill(part.paint)} />
          {textWidth(text, { size, isStrong: true }) + 12 <= part.w && (
            <Text
              x={part.x + part.w / 2}
              y={height / 2 + 4 * u}
              anchor="middle"
              color={inkOn(part.paint)}
              isStrong
            >
              {text}
            </Text>
          )}
        </g>
      );
    }),
    over: (index) => {
      const part = placed[index];
      return part && <path d={shape(part)} fill="none" stroke="var(--ink)" strokeWidth="2" />;
    },
    stops: placed.map((part) => ({
      x: part.x + part.w / 2,
      y: height / 2,
      title: part.category.label,
      rows: [
        { label: data.y?.label ?? "", value: quantity(part.value, unit ?? "number", currency) },
        { label: "Del total", value: `${part.percent}\u00a0%` },
      ],
    })),
    locate: (at) => {
      const index = placed.findIndex((part) => at < part.x + part.w + GAP);
      return index < 0 ? placed.length - 1 : index;
    },
    after: (
      <ul className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(10.5rem,1fr))] gap-x-6 gap-y-1.5 text-sm">
        {placed.map((part) => (
          <li key={part.category.key} className="flex min-w-0 items-center gap-2">
            <i
              aria-hidden="true"
              className="size-2.5 shrink-0 rounded-[3px] forced-color-adjust-none"
              style={{ background: fill(part.paint) }}
            />
            <span className="truncate text-ink-2">{part.category.label}</span>
            <span className="ms-auto whitespace-nowrap font-[600]">
              {valueText(part.value, unit, currency)}
            </span>
          </li>
        ))}
      </ul>
    ),
  };
}

// ── Mapa de calor ────────────────────────────────────────────────────────────
function heatmap(data: ChartData, { width, u }: Frame): Plot {
  const series = data.series ?? [];
  const categories = data.categories ?? [];
  const currency = data.currency ?? "EUR";
  const unit = data.y?.unit;
  const size = 12 * u;
  const names = series.map((item) => shorten(item.label, width * 0.3, { size }));
  const left = Math.max(0, ...names.map((name) => textWidth(name, { size }))) + 10 * u;
  const isSmall = categories.length <= 4 && names.length <= 4;
  const top = 22 * u;
  const cellH = (isSmall ? 48 : 28) * u;
  const cellW = Math.min((width - left) / Math.max(categories.length, 1), (isSmall ? 160 : 120) * u);
  const rowTitle = data.group ? `${data.group.label} ↓` : "";
  let peak = Math.max(0, ...known(series));
  // Un solo elemento no puede verse como el máximo de la escala.
  if (unit === "count") peak = Math.max(peak, 4);
  const bottom = top + names.length * cellH;
  const centers = categories.map((_, index) => left + cellW * (index + 0.5));

  const cells = series.flatMap((item, row) =>
    categories.map((category, column) => {
      const value = item.values[column] ?? 0;
      const paint = value ? heatPaint(value, peak) : "sunken";
      const text =
        value && (unit === "hours" || unit === "count")
          ? String(Math.round(value))
          : valueText(value, unit, currency);
      const [x, y] = [left + column * cellW, top + row * cellH];
      const fits = textWidth(text, { size, isStrong: true }) <= cellW - 6;
      return (
        <g key={`${item.key}-${category.key}`}>
          <rect x={x} y={y} width={Math.max(cellW - GAP, 1)} height={cellH - GAP} rx="3" fill={fill(paint)} />
          {value !== 0 && fits && (
            <Text
              x={x + (cellW - GAP) / 2}
              y={y + (cellH - GAP) / 2 + 4 * u}
              anchor="middle"
              color={inkOn(paint)}
              isStrong
            >
              {text}
            </Text>
          )}
        </g>
      );
    }),
  );
  return {
    height: bottom + 22 * u,
    legend: [],
    perRow: categories.length,
    marks: (
      <>
        <Text x={0} y={11 * u} size={0.6875}>
          {rowTitle}
        </Text>
        {data.x && (
          <Text x={Math.max(left, textWidth(rowTitle, { size: 11 * u }) + 14 * u)} y={11 * u} size={0.6875}>
            {data.x.label} →
          </Text>
        )}
        {names.map((name, row) => (
          <Text
            key={series[row]?.key}
            x={left - 10 * u}
            y={top + row * cellH + cellH / 2 + 3 * u}
            anchor="end"
            color="var(--ink)"
          >
            {name}
          </Text>
        ))}
        {cells}
        <XLabels
          categories={categories}
          centers={centers}
          band={cellW}
          y={bottom + 15 * u}
          width={width}
          u={u}
        />
      </>
    ),
    over: (index) => (
      <rect
        x={left + (index % categories.length) * cellW}
        y={top + Math.floor(index / categories.length) * cellH}
        width={Math.max(cellW - GAP, 1)}
        height={cellH - GAP}
        rx="3"
        fill="none"
        stroke="var(--ink)"
        strokeWidth="2"
      />
    ),
    stops: series.flatMap((item, row) =>
      categories.map((category, column) => ({
        x: left + (column + 0.5) * cellW,
        y: top + (row + 0.5) * cellH,
        title: `${item.label} · ${category.label}`,
        rows: [
          {
            label: data.y?.label ?? "",
            value: quantity(item.values[column] ?? 0, unit ?? "number", currency),
          },
        ],
      })),
    ),
    locate: (x, y) =>
      clamp(Math.floor((y - top) / cellH), 0, names.length - 1) * categories.length +
      clamp(Math.floor((x - left) / cellW), 0, categories.length - 1),
  };
}

// ── Dispersión ───────────────────────────────────────────────────────────────
type Area = [x1: number, y1: number, x2: number, y2: number];

const overlaps = (a: Area, b: Area) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];

/** Sitio para el nombre de un punto: derecha, izquierda, encima o debajo. */
function freeSpot(
  x: number,
  y: number,
  w: number,
  limits: Area,
  taken: readonly Area[],
  u: number,
): Point | null {
  const spots: Point[] = [
    [x + 11, y + 4 * u],
    [x - 11 - w, y + 4 * u],
    [x - w / 2, y - 11],
    [x - w / 2, y + 20 * u],
  ];
  for (const [px, py] of spots) {
    const box: Area = [px, py - 10 * u, px + w, py + 3 * u];
    const isInside = box[0] >= limits[0] && box[2] <= limits[2] && box[1] >= limits[1] && box[3] <= limits[3];
    if (isInside && !taken.some((other) => overlaps(box, other))) return [px, py];
  }
  return null;
}

function scatter(data: ChartData, { width, height, u }: Frame): Plot {
  const points = [...(data.points ?? [])].sort((a, b) => a.x - b.x);
  const references = data.references ?? [];
  const currency = data.currency ?? "EUR";
  const [xUnit, yUnit] = [data.x?.unit, data.y?.unit];
  const size = 12 * u;
  const total = height ?? (width > 400 * u ? 314 : 264) * u;
  const top = 22 * u;
  const bottom = total - 42 * u;
  const y = valueScale(
    [...points.map((p) => p.y), ...references.filter((r) => r.axis !== "x").map((r) => r.value)],
    bottom,
    top,
    { unit: yUnit ?? null },
  );
  const left = axisWidth(y.ticks, yUnit, currency, u);
  const x = valueScale(
    [...points.map((p) => p.x), ...references.filter((r) => r.axis === "x").map((r) => r.value)],
    left + 8 * u,
    width - 12 * u,
    { unit: xUnit ?? null },
  );
  const spots = points.map((point) => ({ x: x(point.x), y: y(point.y), label: point.label, key: point.key }));
  const taken: Area[] = spots.map((spot) => [spot.x - 7, spot.y - 7, spot.x + 7, spot.y + 7]);
  const rules = references.map((item): Area => {
    const at = item.axis === "x" ? x(item.value) : y(item.value);
    return item.axis === "x" ? [at - 2, top, at + 2, bottom] : [left, at - 2, width, at + 2];
  });
  const labels = spots.map((spot) => {
    const text = shorten(spot.label, 150 * u, { size });
    const w = textWidth(text, { size });
    const limits: Area = [left, top - 10 * u, width, bottom];
    const free =
      freeSpot(spot.x, spot.y, w, limits, [...taken, ...rules], u) ??
      freeSpot(spot.x, spot.y, w, limits, taken, u);
    if (free) taken.push([free[0], free[1] - 10 * u, free[0] + w, free[1] + 3 * u]);
    return free && { key: spot.key, x: free[0], y: free[1], text };
  });
  return {
    height: total,
    legend: [],
    marks: (
      <>
        <Grid scale={y} left={left} right={width} unit={yUnit} currency={currency} u={u} />
        {x.ticks.map((tick) => (
          <Text key={tick} x={x(tick)} y={bottom + 18 * u} anchor="middle" isFigures>
            {tickText(tick, xUnit, currency)}
          </Text>
        ))}
        {references.map((item) => {
          const at = item.axis === "x" ? x(item.value) : y(item.value);
          const ends =
            item.axis === "x"
              ? { x1: at, x2: at, y1: top, y2: bottom }
              : { x1: left, x2: width, y1: at, y2: at };
          return (
            <line
              key={`${item.axis}${item.value}`}
              {...ends}
              stroke="var(--ink-2)"
              strokeWidth="1.5"
              strokeDasharray="4 3"
            />
          );
        })}
        <Text x={0} y={11 * u} size={0.6875}>
          {data.y?.label}
        </Text>
        <Text x={width} y={bottom + 37 * u} anchor="end" size={0.6875}>
          {data.x?.label}
        </Text>
        {spots.map((spot) => (
          <Dot key={spot.key} x={spot.x} y={spot.y} paint="s1" r={5} />
        ))}
        {labels.map(
          (label) =>
            label && (
              <Text key={label.key} x={label.x} y={label.y} color="var(--ink)" halo>
                {label.text}
              </Text>
            ),
        )}
      </>
    ),
    over: (index) => {
      const spot = spots[index];
      return spot && <circle cx={spot.x} cy={spot.y} r="9" fill="none" stroke="var(--ink)" strokeWidth="2" />;
    },
    stops: points.map((point, index) => ({
      x: spots[index]?.x ?? 0,
      y: spots[index]?.y ?? 0,
      title: point.label,
      rows: [
        { label: data.x?.label ?? "", value: quantity(point.x, xUnit ?? "number", currency) },
        { label: data.y?.label ?? "", value: quantity(point.y, yUnit ?? "number", currency) },
      ],
    })),
    locate: (px, py) => {
      let best = 0;
      let nearest = Number.POSITIVE_INFINITY;
      spots.forEach((spot, index) => {
        const distance = (spot.x - px) ** 2 + (spot.y - py) ** 2;
        if (distance < nearest) [best, nearest] = [index, distance];
      });
      return best;
    },
  };
}

const KINDS = { bar: columns, hbar: rows, line: lines, area: lines, share, heatmap, scatter };

export function isDrawable(data: ChartData): boolean {
  return data.type in KINDS && !data.is_empty;
}

export function plot(data: ChartData, frame: Frame): Plot {
  const draw = KINDS[data.type as keyof typeof KINDS];
  return draw(data, frame);
}
