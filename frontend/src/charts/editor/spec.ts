// Reglas para armar un gráfico: qué admite cada tipo y cómo se adapta lo que ya había elegido.
import type {
  AppApiV1ChartsCatalogOut as CatalogOut,
  ChartSpec,
  ChartType,
  DatasetOut,
  Dimension,
  FieldOut,
  Filter,
  Measure,
} from "@/api/schema";

interface Shape {
  /** Qué va en el eje. `date` = solo fechas; `name` = todo menos fechas. */
  x: "none" | "any" | "date" | "name";
  series: "no" | "maybe" | "yes";
  measures: readonly [min: number, max: number];
}

export const SHAPES: Record<ChartType, Shape> = {
  bar: { x: "any", series: "maybe", measures: [1, 4] },
  hbar: { x: "any", series: "maybe", measures: [1, 4] },
  line: { x: "date", series: "maybe", measures: [1, 4] },
  area: { x: "date", series: "maybe", measures: [1, 4] },
  share: { x: "name", series: "no", measures: [1, 1] },
  heatmap: { x: "any", series: "yes", measures: [1, 1] },
  scatter: { x: "name", series: "no", measures: [2, 2] },
  stat: { x: "none", series: "no", measures: [1, 1] },
  table: { x: "any", series: "no", measures: [1, 6] },
  list: { x: "none", series: "no", measures: [0, 0] },
};

export const COUNT: Measure = { agg: "count" };

export const isDimension = (field: FieldOut) => field.kind !== "number";
export const isNumber = (field: FieldOut) => field.kind === "number";
/** Sumar porcentajes no significa nada. */
export const isRate = (field: FieldOut) => ["pct", "chance", "ratio"].includes(field.unit);

export function fieldsFor(data: DatasetOut, place: Shape["x"] | "series"): FieldOut[] {
  return data.fields.filter((field) => {
    if (!isDimension(field)) return false;
    if (place === "date") return field.kind === "date";
    if (place === "name") return field.kind !== "date";
    return true;
  });
}

const fieldOf = (data: DatasetOut, key: string | null | undefined) =>
  data.fields.find((field) => field.key === key);

/** Si estos datos dan para un gráfico así. Sin fechas no hay evolución que dibujar. */
export const isPossible = (type: ChartType, data: DatasetOut) =>
  SHAPES[type].x !== "date" || fieldsFor(data, "date").length > 0;

/** Lo más útil para empezar: un estado o una categoría antes que el nombre de cada registro. */
function firstDimension(data: DatasetOut, place: Shape["x"] | "series", taken?: string): Dimension | null {
  const usable = fieldsFor(data, place).filter((field) => field.key !== taken);
  const wanted =
    (place === "date" && fieldOf(data, data.default_date ?? undefined)) ||
    (data.has_metrics && usable.find((field) => field.key === "project")) ||
    usable.find((field) => field.kind === "enum") ||
    usable.find((field) => field.kind === "text" && field.key !== data.title_field) ||
    usable[0];
  return wanted ? { field: wanted.key } : null;
}

type Kpis = CatalogOut["kpis"];

function unitOf(measure: Measure, data: DatasetOut, kpis: Kpis): string {
  if (measure.kpi) return kpis.find((kpi) => kpi.key === measure.kpi)?.unit ?? "";
  if (!measure.field || measure.agg === "count" || measure.agg === "distinct") return "count";
  return fieldOf(data, measure.field)?.unit ?? "";
}

/** Si lo que mide se puede ir sumando: un recuento o una suma, nunca una media ni un KPI. */
export function isAdditive(measure: Measure, data: DatasetOut): boolean {
  if (measure.kpi) return false;
  if (!measure.field || measure.agg === "count") return true;
  const field = fieldOf(data, measure.field);
  if (!field || isRate(field)) return false;
  return measure.agg === "sum" || (!measure.agg && !field.is_metric);
}

/** La misma medida como parte de un todo, si tiene sentido: los plazos de cada proyecto no se suman. */
export function asPart(measure: Measure, data: DatasetOut): Measure | null {
  if (isAdditive(measure, data)) return measure;
  const field = measure.kpi || measure.agg ? undefined : fieldOf(data, measure.field);
  const isTotal = field?.is_metric && !isRate(field) && field.unit !== "days";
  return isTotal ? { ...measure, agg: "sum" } : null;
}

/** Las que caben en un gráfico de este tipo. En un mismo eje, solo las de la unidad de la primera. */
function fitting(measures: readonly Measure[], type: ChartType, data: DatasetOut, kpis: Kpis): Measure[] {
  if (type === "table" || type === "scatter") return [...measures];
  if (type === "share") return measures.map((one) => asPart(one, data)).filter((one) => one !== null);
  const unit = measures[0] && unitOf(measures[0], data, kpis);
  return measures.filter((one) => unitOf(one, data, kpis) === unit);
}

/** Otra medida que pueda ir con las que hay, o nada si no queda ninguna. */
export function nextMeasure(spec: ChartSpec, data: DatasetOut, kpis: Kpis): Measure | null {
  const used = spec.measures ?? [];
  const taken = new Set(used.map(measureKey));
  const usual = ["spi", "cpi", "progress", "delay_probability", "risk_exposure"];
  const options: Measure[] = [
    ...(data.has_metrics ? [...new Set([...usual, ...kpis.map((kpi) => kpi.key)])] : []).map((kpi) => ({
      kpi,
    })),
    ...data.fields.filter(isNumber).map((field) => ({ field: field.key })),
    COUNT,
  ];
  const isNew = (one: Measure) =>
    !taken.has(measureKey(one)) && fitting([...used, one], spec.type, data, kpis).length > used.length;
  return options.find(isNew) ?? null;
}

function firstMeasures(data: DatasetOut, count: number, type: ChartType): Measure[] {
  if (data.has_metrics && type === "share") {
    // De un KPI no salen partes: se reparte la primera cantidad que haya.
    const parts = data.fields.filter(isNumber).map((field) => asPart({ field: field.key }, data));
    return parts.filter((one) => one !== null).slice(0, 1);
  }
  if (data.has_metrics) return [{ kpi: "spi" }, { kpi: "cpi" }].slice(0, count);
  const numbers = data.fields.filter(isNumber).slice(0, count);
  return count > 1 ? numbers.map((field) => ({ field: field.key })) : [COUNT];
}

/** Cambia de tipo conservando lo elegido que siga teniendo sentido. */
export function withType(spec: ChartSpec, type: ChartType, data: DatasetOut, kpis: Kpis): ChartSpec {
  const shape = SHAPES[type];
  const keep = (dimension: Dimension | null | undefined, place: Shape["x"] | "series") =>
    dimension && fieldsFor(data, place).some((field) => field.key === dimension.field) ? dimension : null;
  const x = shape.x === "none" ? null : (keep(spec.x, shape.x) ?? firstDimension(data, shape.x));
  let series = shape.series === "no" ? null : keep(spec.series, "series");
  if (series && series.field === x?.field) series = null;
  if (shape.series === "yes") series ??= firstDimension(data, "series", x?.field);
  const [least, most] = shape.measures;
  let measures = fitting(spec.measures ?? [], type, data, kpis).slice(0, series ? 1 : most);
  if (measures.length < least) measures = firstMeasures(data, least, type);
  const next: ChartSpec = { ...spec, type, x, series, measures, cumulative: false, target: null };
  if (type === "list") {
    next.columns = spec.columns?.length ? spec.columns : firstColumns(data);
    next.order_by = spec.order_by ?? data.default_date;
  } else {
    next.columns = [];
    next.order_by = null;
  }
  return next;
}

function firstColumns(data: DatasetOut): string[] {
  const wanted = [data.title_field, "project", "owner", "status", data.default_date];
  return [...new Set(wanted)].filter((key): key is string => Boolean(key && fieldOf(data, key))).slice(0, 5);
}

export function startWith(data: DatasetOut): ChartSpec {
  const type = data.key === "history" ? "line" : "hbar";
  return withType({ type, dataset: data.key, measures: [] }, type, data, []);
}

// ── Medidas ─────────────────────────────────────────────────────────────

export const measureKey = (measure: Measure): string =>
  measure.kpi
    ? `kpi:${measure.kpi}`
    : measure.field && measure.agg !== "count"
      ? `field:${measure.field}`
      : "count";

export function measureOf(key: string, agg?: Measure["agg"]): Measure {
  const [kind, name] = key.split(/:(.*)/s);
  if (kind === "kpi" && name) return { kpi: name };
  if (kind === "field" && name) return agg ? { field: name, agg } : { field: name };
  return COUNT;
}

// ── Filtros ─────────────────────────────────────────────────────────────

export const OPS: Record<string, readonly Filter["op"][]> = {
  text: ["in", "not_in", "empty", "not_empty"],
  enum: ["in", "not_in", "empty", "not_empty"],
  flag: ["in"],
  number: ["gte", "lte", "empty", "not_empty"],
  date: ["last_days", "next_days", "gte", "lte", "empty", "not_empty"],
};

export const OP_NAMES: Record<NonNullable<Filter["op"]>, string> = {
  in: "es",
  not_in: "no es",
  gte: "desde",
  lte: "hasta",
  last_days: "en los últimos",
  next_days: "en los próximos",
  empty: "no tiene dato",
  not_empty: "tiene dato",
};

/** Un filtro nuevo, con un valor que ya sirve para que el gráfico no se rompa mientras se elige. */
export function filterOn(field: FieldOut, op = OPS[field.kind]?.[0] ?? "in"): Filter {
  if (op === "empty" || op === "not_empty") return { field: field.key, op, values: [] };
  if (op === "last_days" || op === "next_days") return { field: field.key, op, values: [30] };
  if (field.kind === "flag") return { field: field.key, op, values: ["true"] };
  if (field.kind === "number") return { field: field.key, op, values: [0] };
  return { field: field.key, op, values: [] };
}

/** Los filtros a medio escribir no se mandan: el gráfico sigue enseñando lo último que valía. */
export function ready(spec: ChartSpec): ChartSpec {
  const isWhole = (filter: Filter) =>
    filter.op === "empty" || filter.op === "not_empty" || Boolean(filter.values?.length);
  return { ...spec, filters: (spec.filters ?? []).filter(isWhole) };
}
