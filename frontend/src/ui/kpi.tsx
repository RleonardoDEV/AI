import type { CSSProperties } from "react";
import type { HealthStatus, KpiOut } from "@/api/schema";
import { Spark } from "@/charts/spark";
import { cx } from "@/lib/cx";
import { compact, quantity } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { StatusIcon } from "./icons";
import { Popover } from "./menu";
import { Claim, Delta } from "./status";

/** Los nombres que no caben en una tira de seis. */
const SHORT: Record<string, string> = {
  spi: "Plazo (SPI)",
  cpi: "Coste (CPI)",
  eac: "Coste final (EAC)",
  eac_variance: "Desvío al cierre",
  tcpi: "Necesario (TCPI)",
};

export function kpiText(kpi: Pick<KpiOut, "value" | "unit">, currency: string): string {
  if (kpi.value === null || kpi.value === undefined) return "—";
  return kpi.unit === "currency"
    ? compact(kpi.value, kpi.unit, currency)
    : quantity(kpi.value, kpi.unit, currency);
}

/** Un indicador: su nombre, su valor, cómo ha cambiado y la forma de las últimas semanas. */
export function KpiFigure({ kpi, currency }: { kpi: KpiOut; currency: string }) {
  return (
    <div className="grid min-w-0 content-start gap-1">
      <Popover
        label={kpi.name}
        trigger={
          <button
            type="button"
            className="max-w-full justify-self-start truncate rounded-sm text-start text-ink-2 text-sm decoration-dotted underline-offset-3 hover:text-ink hover:underline"
          >
            {SHORT[kpi.key] ?? kpi.name}
          </button>
        }
      >
        <KpiOrigin kpi={kpi} currency={currency} />
      </Popover>
      <p className="wide flex items-center gap-1.5 whitespace-nowrap font-[620] text-xl">
        {kpiText(kpi, currency)}
        {kpi.status && kpi.status !== "GREEN" && kpi.status !== "UNKNOWN" && (
          <StatusIcon status={kpi.status} size={14} label={HEALTH[kpi.status]} />
        )}
      </p>
      <div className="flex items-end justify-between gap-2">
        <Delta kpi={kpi} currency={currency} />
        <Spark series={kpi.series} width={60} height={22} />
      </div>
    </div>
  );
}

const STEPS: readonly (readonly [key: string, status: HealthStatus])[] = [
  ["yellow", "YELLOW"],
  ["orange", "ORANGE"],
  ["red", "RED"],
];

/** De dónde sale un indicador: qué mide, con qué cifras y a partir de cuándo preocupa. */
export function KpiOrigin({
  kpi,
  currency,
  isWide,
}: {
  kpi: KpiOut;
  currency: string;
  /** En una ficha, donde el nombre ya está arriba y sobra sitio. */
  isWide?: boolean;
}) {
  const text = (value: number) => quantity(value, kpi.unit, currency);
  const steps = STEPS.flatMap(([key, status]) => {
    const limit = kpi.thresholds?.[key];
    return typeof limit === "number" ? [{ status, limit }] : [];
  });
  // Un indicador que es un dato suelto no tiene cuenta que enseñar.
  const isCount = kpi.inputs.length > 1 || kpi.inputs[0]?.key !== kpi.formula;
  return (
    <div className={cx("grid gap-3", isWide ? "max-w-prose" : "w-72 text-sm")}>
      <div>
        {!isWide && (
          <p className="mb-1 flex items-center justify-between gap-2">
            <b className="font-[620] text-base">{kpi.name}</b>
            <Claim type={kpi.claim} />
          </p>
        )}
        <p className="text-pretty text-ink-2">{kpi.description}</p>
      </div>
      {isCount && kpi.inputs.length > 0 && (
        <div className="border-line border-t pt-2.5">
          <code className="wrap-anywhere block text-[0.8125rem]">{kpi.formula}</code>
          <dl className="mt-1.5 grid gap-1">
            {kpi.inputs.map((input) => (
              <div key={input.key} className="flex justify-between gap-3">
                <dt className="min-w-0 text-ink-2">
                  <code className="text-[0.8125rem]">{input.key}</code>: {input.label}
                </dt>
                <dd className="tnum whitespace-nowrap">{quantity(input.value, input.unit, currency)}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {(steps.length > 0 || typeof kpi.target === "number") && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-line border-t pt-2.5 text-ink-2">
          {typeof kpi.target === "number" && <span>Objetivo: {text(kpi.target)}</span>}
          {steps.map(({ status, limit }) => (
            <span key={status} className="inline-flex items-center gap-1">
              <StatusIcon status={status} size={13} label={HEALTH[status]} />
              {kpi.direction === "up" ? "<" : ">"} {text(limit)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/** El sitio de un indicador que aún no ha llegado, con el alto que tendrá. */
function KpiHole() {
  return (
    <div aria-hidden="true" className="grid content-start gap-1">
      <p className="text-sm">
        <span className="bone inline-block h-3 w-24 max-w-full" />
      </p>
      <p className="text-xl">
        <span className="bone inline-block h-5 w-16" />
      </p>
      <div className="h-5.5" />
    </div>
  );
}

/**
 * Tira de indicadores separados por líneas finas; pasa a dos columnas en el teléfono. Mientras
 * llegan (`undefined`) les guarda el sitio, para que lo de abajo no salte.
 */
export function KpiStrip({
  kpis,
  count = 6,
  currency,
}: {
  kpis: readonly KpiOut[] | undefined;
  /** Cuántos se esperan. */
  count?: number;
  currency: string;
}) {
  const cells = kpis ?? Array.from({ length: count }, (_, index) => index);
  return (
    <div className="@container">
      <ul
        aria-busy={!kpis}
        style={{ "--columns": Math.min(cells.length, 6) } as CSSProperties}
        className="grid grid-cols-2 border-line border-t @3xl:grid-cols-3 @5xl:grid-cols-[repeat(var(--columns),minmax(0,1fr))]"
      >
        {cells.map((kpi) => (
          <li
            key={typeof kpi === "number" ? kpi : kpi.key}
            className="border-line border-b py-3.5 ps-4 pe-3 @3xl:not-nth-[3n+1]:border-s @5xl:border-s @max-3xl:even:border-s @max-3xl:odd:ps-0 @3xl:@max-5xl:nth-[3n+1]:ps-0 @5xl:first:border-s-0 @5xl:first:ps-0"
          >
            {typeof kpi === "number" ? <KpiHole /> : <KpiFigure kpi={kpi} currency={currency} />}
          </li>
        ))}
      </ul>
    </div>
  );
}
