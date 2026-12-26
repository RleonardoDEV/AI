import { useQuery } from "@tanstack/react-query";
import {
  ChartArea,
  ChartBar,
  ChartColumn,
  ChartLine,
  ChartScatter,
  ChevronDown,
  Grid3x3,
  Hash,
  type LucideIcon,
  Plus,
  RectangleHorizontal,
  Rows3,
  Table2,
  X,
} from "lucide-react";
import { type ComponentProps, type ReactNode, useId } from "react";
import { q } from "@/api/queries";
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
import { cx } from "@/lib/cx";
import { listed } from "@/lib/format";
import { Button, IconButton } from "@/ui/button";
import { inputClass, parseNumber, Switch, writeNumber } from "@/ui/form";
import { Popover } from "@/ui/menu";
import {
  asPart,
  COUNT,
  fieldsFor,
  filterOn,
  isAdditive,
  isNumber,
  isPossible,
  isRate,
  measureKey,
  measureOf,
  nextMeasure,
  OP_NAMES,
  OPS,
  SHAPES,
  startWith,
  withType,
} from "./spec";

const ICONS: Record<ChartType, LucideIcon> = {
  bar: ChartColumn,
  hbar: ChartBar,
  line: ChartLine,
  area: ChartArea,
  share: RectangleHorizontal,
  heatmap: Grid3x3,
  scatter: ChartScatter,
  stat: Hash,
  table: Table2,
  list: Rows3,
};

export function TypeIcon({ type, className }: { type: ChartType; className?: string }) {
  const Icon = ICONS[type];
  return <Icon size={18} strokeWidth={1.75} aria-hidden="true" className={className} />;
}

/** Todo lo que se puede decidir de un gráfico, pieza a pieza. */
export function Builder({
  catalog,
  spec,
  onChange,
}: {
  catalog: CatalogOut;
  spec: ChartSpec;
  onChange: (spec: ChartSpec) => void;
}) {
  const data = catalog.datasets.find((item) => item.key === spec.dataset) ?? catalog.datasets[0];
  if (!data) return null;
  const shape = SHAPES[spec.type];
  const set = (patch: Partial<ChartSpec>) => onChange({ ...spec, ...patch });
  const measures = spec.measures ?? [];
  const other =
    measures.length < shape.measures[1] && !spec.series ? nextMeasure(spec, data, catalog.kpis) : null;
  const xField = data.fields.find((field) => field.key === spec.x?.field);
  const isTime = xField?.kind === "date";

  return (
    <div className="grid gap-5">
      <Group label="Datos">
        <Pick
          aria-label="Datos"
          value={spec.dataset}
          onChange={(event) => {
            const next = catalog.datasets.find((item) => item.key === event.target.value);
            if (next) onChange({ ...startWith(next), title: spec.title ?? null });
          }}
        >
          {catalog.datasets.map((item) => (
            <option key={item.key} value={item.key}>
              {item.label}
            </option>
          ))}
        </Pick>
        <p className="text-ink-2 text-sm">{data.description}</p>
      </Group>

      <Group label="Tipo">
        <Types
          catalog={catalog}
          data={data}
          value={spec.type}
          onChange={(type) => onChange(withType(spec, type, data, catalog.kpis))}
        />
      </Group>

      {shape.x !== "none" && (
        <Group
          label={
            spec.type === "scatter"
              ? "Cada punto es"
              : spec.type === "table"
                ? "Cada fila es"
                : "Se agrupa por"
          }
        >
          <DimensionPick
            label="Se agrupa por"
            data={data}
            place={shape.x}
            grains={catalog.grains}
            value={spec.x}
            onChange={(x) =>
              set({ x, series: spec.series?.field === x?.field ? null : (spec.series ?? null) })
            }
          />
        </Group>
      )}

      {spec.type === "list" ? (
        <Group label="Columnas">
          <Columns data={data} value={spec.columns ?? []} onChange={(columns) => set({ columns })} />
        </Group>
      ) : (
        <Group label={shape.measures[1] > 1 ? "Qué se mide" : "Medida"}>
          {measures.map((measure, index) => (
            <MeasurePick
              // biome-ignore lint/suspicious/noArrayIndexKey: el orden es lo que distingue una medida de otra
              key={index}
              catalog={catalog}
              data={data}
              value={measure}
              isPart={spec.type === "share"}
              onChange={(next) => set({ measures: measures.map((one, at) => (at === index ? next : one)) })}
              onRemove={
                measures.length > shape.measures[0]
                  ? () => set({ measures: measures.filter((_, at) => at !== index) })
                  : undefined
              }
            />
          ))}
          {other && (
            <Button
              size="sm"
              variant="quiet"
              icon={Plus}
              className="-ms-2 justify-self-start"
              onClick={() => set({ measures: [...measures, other] })}
            >
              Otra medida
            </Button>
          )}
        </Group>
      )}

      {shape.series !== "no" && (measures.length === 1 || shape.series === "yes") && (
        <Group label={shape.series === "yes" ? "Filas" : "Desglosado por"}>
          <DimensionPick
            label="Desglosado por"
            data={data}
            place="series"
            grains={catalog.grains}
            value={spec.series}
            empty={shape.series === "yes" ? undefined : "Sin desglose"}
            without={spec.x?.field}
            onChange={(series) => set({ series })}
          />
        </Group>
      )}

      <Group label="Filtros">
        {(spec.filters ?? []).map((filter, index) => (
          <FilterRow
            // biome-ignore lint/suspicious/noArrayIndexKey: puede haber dos filtros del mismo campo
            key={index}
            data={data}
            value={filter}
            onChange={(next) =>
              set({ filters: (spec.filters ?? []).map((one, at) => (at === index ? next : one)) })
            }
            onRemove={() => set({ filters: (spec.filters ?? []).filter((_, at) => at !== index) })}
          />
        ))}
        {(spec.filters ?? []).length < 8 && (
          <Button
            size="sm"
            variant="quiet"
            icon={Plus}
            className="-ms-2 justify-self-start"
            onClick={() => {
              const used = new Set((spec.filters ?? []).map((filter) => filter.field));
              const free = data.fields.filter((field) => !used.has(field.key));
              const field = free.find((one) => one.kind === "enum") ?? free[0] ?? data.fields[0];
              if (field) set({ filters: [...(spec.filters ?? []), filterOn(field)] });
            }}
          >
            Filtro
          </Button>
        )}
      </Group>

      <Group label="Detalles">
        {spec.type === "list" ? (
          <>
            <Row label="Ordenar por">
              <Pick
                value={spec.order_by ?? ""}
                onChange={(event) => set({ order_by: event.target.value || null })}
              >
                <option value="">Sin ordenar</option>
                {data.fields.map((field) => (
                  <option key={field.key} value={field.key}>
                    {field.label}
                  </option>
                ))}
              </Pick>
            </Row>
            <Switch
              label="Lo mayor o más reciente, primero"
              checked={spec.descending ?? false}
              onChange={(descending) => set({ descending })}
            />
          </>
        ) : (
          spec.x &&
          !isTime &&
          spec.type !== "heatmap" &&
          spec.type !== "scatter" && (
            <Row label="Orden">
              <Pick
                value={spec.sort ?? "auto"}
                onChange={(event) => set({ sort: event.target.value as ChartSpec["sort"] })}
              >
                <option value="auto">El natural</option>
                <option value="value_desc">De mayor a menor</option>
                <option value="value_asc">De menor a mayor</option>
                <option value="label">Por nombre</option>
              </Pick>
            </Row>
          )
        )}
        {spec.type !== "stat" && !isTime && (
          <Row label="Cuántos como mucho">
            <NumberBox value={spec.limit ?? null} low={1} high={200} onChange={(limit) => set({ limit })} />
          </Row>
        )}
        {["bar", "hbar", "line", "area", "stat"].includes(spec.type) && (
          <Row label="Línea de objetivo">
            <NumberBox value={spec.target ?? null} onChange={(target) => set({ target })} />
          </Row>
        )}
        {["bar", "hbar", "area"].includes(spec.type) && (spec.series || measures.length > 1) && (
          <Switch label="Apilar" checked={spec.stacked ?? true} onChange={(stacked) => set({ stacked })} />
        )}
        {isTime &&
          ["bar", "line", "area"].includes(spec.type) &&
          measures.every((measure) => isAdditive(measure, data)) && (
            <Switch
              label="Acumular con el tiempo"
              checked={spec.cumulative ?? false}
              onChange={(cumulative) => set({ cumulative })}
            />
          )}
      </Group>
    </div>
  );
}

// ── Piezas ──────────────────────────────────────────────────────────────

function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <fieldset className="grid min-w-0 gap-2">
      <legend className="mb-1.5 font-[600]">{label}</legend>
      {children}
    </fieldset>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    // biome-ignore lint/a11y/noLabelWithoutControl: el control va dentro, en `children`
    <label className="grid grid-cols-[1fr_9.5rem] items-center gap-3">
      <span>{label}</span>
      {children}
    </label>
  );
}

export function Pick({ className, ...rest }: ComponentProps<"select">) {
  return (
    <span className={cx("relative flex min-w-0 items-center", className)}>
      <select className={cx(inputClass, "appearance-none truncate pe-8")} {...rest} />
      <ChevronDown size={16} aria-hidden="true" className="pointer-events-none absolute end-2.5 text-ink-2" />
    </span>
  );
}

function NumberBox({
  value,
  low,
  high,
  onChange,
}: {
  value: number | null;
  low?: number;
  high?: number;
  onChange: (value: number | null) => void;
}) {
  return (
    <input
      className={cx(inputClass, "text-end")}
      inputMode="decimal"
      autoComplete="off"
      placeholder="Sin poner"
      defaultValue={writeNumber(value)}
      onChange={(event) => {
        const next = parseNumber(event.target.value);
        if (next === null) onChange(null);
        else if ((low === undefined || next >= low) && (high === undefined || next <= high)) onChange(next);
      }}
    />
  );
}

function Types({
  catalog,
  data,
  value,
  onChange,
}: {
  catalog: CatalogOut;
  data: DatasetOut;
  value: ChartType;
  onChange: (type: ChartType) => void;
}) {
  const name = useId();
  const chosen = catalog.types.find((type) => type.key === value);
  const missing = catalog.types.filter((type) => !isPossible(type.key as ChartType, data));
  return (
    <>
      <div className="grid grid-cols-5 gap-1.5">
        {catalog.types.map((type) => (
          <label
            key={type.key}
            className="grid cursor-pointer justify-items-center gap-1 rounded-md border border-line px-0.5 py-2 text-center text-ink-2 text-xs hover:bg-hover has-checked:border-accent has-checked:bg-accent-soft has-disabled:cursor-default has-checked:text-ink has-disabled:opacity-45 has-disabled:hover:bg-transparent has-focus-visible:outline-2 has-focus-visible:outline-accent"
          >
            <input
              type="radio"
              name={name}
              className="sr-only"
              checked={type.key === value}
              disabled={missing.includes(type)}
              onChange={() => onChange(type.key as ChartType)}
            />
            <TypeIcon type={type.key as ChartType} />
            {type.label}
          </label>
        ))}
      </div>
      <p className="text-ink-2 text-sm">
        {chosen?.description}
        {missing.length > 0 &&
          ` ${listed(missing.map((type) => type.label))}: necesitan fechas, y estos datos no las tienen.`}
      </p>
    </>
  );
}

function DimensionPick({
  label,
  data,
  place,
  grains,
  value,
  empty,
  without,
  onChange,
}: {
  label: string;
  data: DatasetOut;
  place: "any" | "date" | "name" | "series";
  grains: CatalogOut["grains"];
  value: Dimension | null | undefined;
  empty?: string | undefined;
  without?: string | undefined;
  onChange: (value: Dimension | null) => void;
}) {
  const fields = fieldsFor(data, place).filter((field) => field.key !== without);
  const field = data.fields.find((one) => one.key === value?.field);
  const hasGrain = field?.kind === "date" && data.key !== "workload" && data.key !== "history";
  return (
    <div className={cx("grid gap-2", hasGrain && "grid-cols-[1fr_9.5rem]")}>
      <Pick
        aria-label={label}
        value={value?.field ?? ""}
        onChange={(event) => onChange(event.target.value ? { field: event.target.value } : null)}
      >
        {empty && <option value="">{empty}</option>}
        {fields.map((one) => (
          <option key={one.key} value={one.key}>
            {one.label}
          </option>
        ))}
      </Pick>
      {hasGrain && (
        <Pick
          aria-label="Cada cuánto"
          value={value?.grain ?? ""}
          onChange={(event) =>
            value && onChange({ ...value, grain: (event.target.value || null) as Dimension["grain"] })
          }
        >
          <option value="">Automático</option>
          {grains.map((grain) => (
            <option key={grain.key} value={grain.key}>
              Por {grain.label.toLowerCase()}
            </option>
          ))}
        </Pick>
      )}
    </div>
  );
}

function MeasurePick({
  catalog,
  data,
  value,
  isPart,
  onChange,
  onRemove,
}: {
  catalog: CatalogOut;
  data: DatasetOut;
  value: Measure;
  /** Se va a repartir en partes: solo sirve lo que se puede sumar. */
  isPart: boolean;
  onChange: (value: Measure) => void;
  onRemove: (() => void) | undefined;
}) {
  const fits = (measure: Measure) => (isPart ? asPart(measure, data) : measure);
  const numbers = data.fields.filter((one) => isNumber(one) && fits({ field: one.key }));
  const field = value.kpi ? undefined : numbers.find((one) => one.key === value.field);
  const categories = [...new Set(catalog.kpis.map((kpi) => kpi.category))];
  const aggs = catalog.aggregations.filter(
    (agg) =>
      ["sum", "mean", "min", "max"].includes(agg.key) && !(agg.key === "sum" && field && isRate(field)),
  );
  // Las métricas de proyecto ya saben cómo se combinan: no se pregunta.
  const hasAgg = field && !field.is_metric && !isPart;
  return (
    <div className="flex items-center gap-1.5">
      <div className={cx("grid min-w-0 flex-1 gap-2", hasAgg && "grid-cols-[1fr_7rem]")}>
        <Pick
          aria-label="Medida"
          value={measureKey(value)}
          onChange={(event) => onChange(fits(measureOf(event.target.value)) ?? COUNT)}
        >
          <option value="count">Número de {data.noun}</option>
          {data.has_metrics &&
            !isPart &&
            categories.map((category) => (
              <optgroup key={category} label={`KPI · ${category}`}>
                {catalog.kpis
                  .filter((kpi) => kpi.category === category)
                  .map((kpi) => (
                    <option key={kpi.key} value={`kpi:${kpi.key}`}>
                      {kpi.name}
                    </option>
                  ))}
              </optgroup>
            ))}
          <optgroup label={data.has_metrics ? "Datos" : "Cifras"}>
            {numbers.map((one) => (
              <option key={one.key} value={`field:${one.key}`}>
                {one.label}
              </option>
            ))}
          </optgroup>
        </Pick>
        {hasAgg && (
          <Pick
            aria-label="Cómo se combina"
            value={value.agg ?? (isRate(field) ? "mean" : "sum")}
            onChange={(event) => onChange({ ...value, agg: event.target.value as Measure["agg"] })}
          >
            {aggs.map((agg) => (
              <option key={agg.key} value={agg.key}>
                {agg.label}
              </option>
            ))}
          </Pick>
        )}
      </div>
      {onRemove && <IconButton icon={X} size="sm" label="Quitar esta medida" onClick={onRemove} />}
    </div>
  );
}

function Columns({
  data,
  value,
  onChange,
}: {
  data: DatasetOut;
  value: readonly string[];
  onChange: (value: string[]) => void;
}) {
  return (
    <div className="grid max-h-56 gap-1 overflow-y-auto overscroll-contain rounded-md border border-line p-2">
      {data.fields.map((field) => {
        const isOn = value.includes(field.key);
        return (
          <label
            key={field.key}
            className="flex min-h-7 cursor-pointer items-center gap-2.5 rounded-sm px-1 hover:bg-hover"
          >
            <input
              type="checkbox"
              className="size-4 accent-accent"
              checked={isOn}
              disabled={(!isOn && value.length >= 8) || (isOn && value.length === 1)}
              onChange={() =>
                onChange(isOn ? value.filter((key) => key !== field.key) : [...value, field.key])
              }
            />
            {field.label}
          </label>
        );
      })}
    </div>
  );
}

// ── Filtros ─────────────────────────────────────────────────────────────

function FilterRow({
  data,
  value,
  onChange,
  onRemove,
}: {
  data: DatasetOut;
  value: Filter;
  onChange: (value: Filter) => void;
  onRemove: () => void;
}) {
  const field = data.fields.find((one) => one.key === value.field);
  if (!field) return null;
  const op = value.op ?? "in";
  const first = value.values?.[0];
  const isDays = op === "last_days" || op === "next_days";
  return (
    <div className="grid gap-1.5 rounded-md bg-sunken p-2">
      <div className="flex items-center gap-1.5">
        <Pick
          aria-label="Campo del filtro"
          className="flex-1"
          value={field.key}
          onChange={(event) => {
            const next = data.fields.find((one) => one.key === event.target.value);
            if (next) onChange(filterOn(next));
          }}
        >
          {data.fields.map((one) => (
            <option key={one.key} value={one.key}>
              {one.label}
            </option>
          ))}
        </Pick>
        <IconButton icon={X} size="sm" label={`Quitar el filtro de ${field.label}`} onClick={onRemove} />
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        <Pick
          aria-label="Condición"
          value={op}
          onChange={(event) => {
            const next = event.target.value as Filter["op"];
            const isSameKind = (op === "in" || op === "not_in") && (next === "in" || next === "not_in");
            onChange(isSameKind ? { ...value, op: next } : filterOn(field, next));
          }}
        >
          {(OPS[field.kind] ?? []).map((one) => (
            <option key={one} value={one}>
              {OP_NAMES[one ?? "in"]}
            </option>
          ))}
        </Pick>
        {(op === "in" || op === "not_in") && (
          <Values data={data} field={field} value={value} onChange={onChange} />
        )}
        {isDays && (
          <span className="flex items-center gap-2">
            <NumberBox
              value={typeof first === "number" ? first : null}
              low={1}
              high={3650}
              onChange={(days) => onChange({ ...value, values: days === null ? [] : [days] })}
            />
            días
          </span>
        )}
        {(op === "gte" || op === "lte") &&
          (field.kind === "date" ? (
            <input
              type="date"
              aria-label="Fecha"
              className={inputClass}
              value={typeof first === "string" ? first : ""}
              onChange={(event) =>
                onChange({ ...value, values: event.target.value ? [event.target.value] : [] })
              }
            />
          ) : (
            <NumberBox
              value={typeof first === "number" ? first : null}
              onChange={(limit) => onChange({ ...value, values: limit === null ? [] : [limit] })}
            />
          ))}
      </div>
    </div>
  );
}

/** Los valores que se pueden elegir. Los que son texto libre se sacan de los propios datos. */
function Values({
  data,
  field,
  value,
  onChange,
}: {
  data: DatasetOut;
  field: FieldOut;
  value: Filter;
  onChange: (value: Filter) => void;
}) {
  const isFree = !field.options.length;
  const found = useQuery({
    ...q.chart({
      spec: {
        type: "hbar",
        dataset: data.key,
        x: { field: field.key },
        measures: [COUNT],
        sort: "label",
        limit: 60,
      },
    }),
    enabled: isFree,
  });
  const choices = isFree
    ? (found.data?.categories ?? []).map((item) => ({ key: item.key, label: item.label }))
    : field.options;
  const chosen = new Set((value.values ?? []).map(String));
  const names = choices.filter((item) => chosen.has(item.key)).map((item) => item.label);
  return (
    <Popover
      label={`Valores de ${field.label}`}
      align="end"
      trigger={
        <button
          type="button"
          className={cx(
            inputClass,
            "flex items-center justify-between gap-1 text-start",
            !names.length && "text-ink-2",
          )}
        >
          <span className="truncate">{names.length ? names.join(", ") : "Elegir…"}</span>
          <ChevronDown size={16} aria-hidden="true" className="shrink-0 text-ink-2" />
        </button>
      }
    >
      <div className="-m-1 grid max-h-64 min-w-44 gap-0.5 overflow-y-auto overscroll-contain">
        {choices.map((item) => (
          <label
            key={item.key}
            className="flex min-h-8 cursor-pointer items-center gap-2.5 rounded-sm px-2 hover:bg-hover"
          >
            <input
              type="checkbox"
              className="size-4 shrink-0 accent-accent"
              checked={chosen.has(item.key)}
              onChange={() => {
                const next = new Set(chosen);
                if (!next.delete(item.key)) next.add(item.key);
                onChange({ ...value, values: [...next] });
              }}
            />
            {item.label}
          </label>
        ))}
        {!choices.length && (
          <p className="px-2 text-ink-2">{found.isPending ? "Buscando…" : "No hay valores."}</p>
        )}
      </div>
    </Popover>
  );
}
