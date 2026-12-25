import type { KpiOut } from "@/api/schema";
import { Spark } from "@/charts/spark";
import { compact, quantity } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { StatusIcon } from "./icons";
import { Delta } from "./status";

/** Los nombres que no caben en una tira de seis. */
const SHORT: Record<string, string> = { spi: "Plazo (SPI)", cpi: "Coste (CPI)", eac: "Coste final (EAC)" };

/** Un indicador: su nombre, su valor, cómo ha cambiado y la forma de las últimas semanas. */
export function KpiFigure({ kpi, currency }: { kpi: KpiOut; currency: string }) {
  const { value } = kpi;
  const text =
    value === null
      ? "—"
      : kpi.unit === "currency"
        ? compact(value, kpi.unit, currency)
        : quantity(value, kpi.unit, currency);
  return (
    <div className="grid min-w-0 content-start gap-1" title={kpi.description}>
      <p className="truncate text-ink-2 text-sm">{SHORT[kpi.key] ?? kpi.name}</p>
      <p className="wide flex items-center gap-1.5 whitespace-nowrap font-[620] text-xl">
        {text}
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

/** Tira de indicadores separados por líneas finas; pasa a dos columnas en el teléfono. */
export function KpiStrip({ kpis, currency }: { kpis: readonly KpiOut[]; currency: string }) {
  return (
    <div className="@container">
      <ul className="grid grid-cols-2 border-line border-t @3xl:grid-cols-3 @5xl:grid-cols-6">
        {kpis.map((kpi) => (
          <li
            key={kpi.key}
            className="border-line border-b py-3.5 ps-4 pe-3 @3xl:not-nth-[3n+1]:border-s @5xl:border-s @max-3xl:even:border-s @max-3xl:odd:ps-0 @3xl:@max-5xl:nth-[3n+1]:ps-0 @5xl:first:border-s-0 @5xl:first:ps-0"
          >
            <KpiFigure kpi={kpi} currency={currency} />
          </li>
        ))}
      </ul>
    </div>
  );
}
