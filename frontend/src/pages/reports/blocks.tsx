// Cómo se ve cada bloque de un informe: igual que al exportarlo, y escribible en su sitio.
import { X } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import type { ChartBlock, HealthBlock, HealthRow, KpisBlock } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { Spark } from "@/charts/spark";
import { cx } from "@/lib/cx";
import { listed, longDate } from "@/lib/format";
import { DIMENSION, HEALTH, HEALTH_ORDER } from "@/lib/labels";
import { afterPress } from "@/lib/press";
import { IconButton } from "@/ui/button";
import { StatusIcon } from "@/ui/icons";
import { kpiText } from "@/ui/kpi";
import { Marks, StatementList } from "@/ui/statements";
import { Delta, Health } from "@/ui/status";
import { type Column, DataTable } from "@/ui/table";
import { Tip } from "@/ui/tip";
import type { Facts } from "./draft";

const grows = typeof CSS !== "undefined" && CSS.supports("field-sizing", "content");

/** Texto que se escribe en su sitio: parece el documento, no un formulario. */
export function Prose({
  label,
  value,
  onChange,
  onEmpty,
  isLine,
  isSnug,
  isNew,
  placeholder,
  maxLength,
  className,
}: {
  label: string;
  value: string;
  onChange: (text: string) => void;
  /** Se deja en blanco y se sale: ya no hace falta. */
  onEmpty: () => void;
  /** Un título o una frase: Intro termina en vez de partir la línea. */
  isLine?: boolean;
  /** Ocupa lo que ocupa el texto, no toda la línea. */
  isSnug?: boolean;
  /** Recién añadido: el cursor va aquí. */
  isNew?: boolean;
  placeholder?: string;
  maxLength: number;
  className?: string;
}) {
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (isNew) field.current?.focus();
  }, [isNew]);
  return (
    <textarea
      ref={field}
      aria-label={label}
      value={value}
      placeholder={placeholder}
      maxLength={maxLength}
      // Donde el campo no crece solo, se calcula el alto por lo que ocupa el texto.
      rows={grows ? 1 : Math.max(1, value.split("\n").length, Math.ceil(value.length / 80))}
      className={cx(
        "field-sizing-content block resize-none rounded-sm bg-transparent px-1.5 py-0.5 placeholder:text-ink-2 hover:bg-hover focus:bg-surface",
        // Lo que va detrás de una frase corta se queda a su lado, no al final de la línea.
        isSnug && grows ? "min-w-40" : "w-full",
        className,
      )}
      onChange={(event) => onChange(isLine ? event.target.value.replace(/\n+/g, " ") : event.target.value)}
      onBlur={() => {
        if (value.trim()) return;
        afterPress(() => {
          const now = field.current;
          const isBack = now && (now === document.activeElement || now.value.trim());
          if (!isBack) onEmpty();
        });
      }}
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "Escape" || (isLine && event.key === "Enter")) {
          event.preventDefault();
          event.currentTarget.blur();
        }
      }}
    />
  );
}

// ── Frases con su fuente ─────────────────────────────────────────────────

export interface LineTools {
  onWrite: (key: string, text: string) => void;
  onRemove: (key: string) => void;
}

export function Statements({
  piece,
  name,
  isLead,
  tools,
}: {
  piece: Facts;
  name: string;
  isLead: boolean;
  tools: LineTools | undefined;
}) {
  const lines = piece.items.filter((line) => !line.isGone);
  if (!lines.length) return <p className="text-ink-2">Este apartado se ha quedado sin frases.</p>;
  if (!tools) return <StatementList items={lines} evidence={piece.evidence} isLead={isLead} />;
  return (
    <StatementList
      items={lines}
      evidence={piece.evidence}
      isLead={isLead}
      isWritten
      keyOf={(line) => line.key}
    >
      {(line, index, className) => (
        <span className="group/line flex min-w-0 flex-1 items-start gap-1.5 @max-2xl:flex-wrap">
          <Prose
            label={`Frase ${index + 1} de «${name}»`}
            value={line.text}
            isLine
            isSnug
            maxLength={1200}
            onChange={(text) => tools.onWrite(line.key, text)}
            onEmpty={() => tools.onRemove(line.key)}
            className={cx("-ms-1.5 max-w-prose", className)}
          />
          <Marks item={line} />
          <IconButton
            icon={X}
            size="sm"
            label={`Quitar la frase ${index + 1} de «${name}»`}
            hint="Quitar la frase"
            // Con poco sitio solo sale en la frase que se está tocando.
            className="-mt-0.5 opacity-0 focus-visible:opacity-100 group-focus-within/line:opacity-100 group-hover/line:opacity-100 @max-2xl:not-group-focus-within/line:hidden"
            // Sin mover el foco: si se va del texto, el botón desaparece antes de pulsarlo.
            onPointerDown={(event) => event.preventDefault()}
            onClick={() => tools.onRemove(line.key)}
          />
        </span>
      )}
    </StatementList>
  );
}

// ── Indicadores y salud ──────────────────────────────────────────────────

export function Kpis({ piece }: { piece: KpisBlock }) {
  return (
    <ul className="grid grid-cols-2 gap-x-6 border-line border-y @2xl:grid-cols-4">
      {piece.items.map((kpi) => (
        <li key={kpi.key} className="grid min-w-0 content-start gap-1 py-3">
          <Tip text={kpi.description}>
            {/* biome-ignore lint/a11y/noNoninteractiveTabindex: se llega con el teclado para leer qué mide */}
            <span tabIndex={0} className="w-fit cursor-help rounded-sm text-ink-2 text-sm">
              {kpi.name}
            </span>
          </Tip>
          <p className="wide flex items-center gap-1.5 whitespace-nowrap font-[620] text-xl">
            {kpiText(kpi, piece.currency)}
            {kpi.status && kpi.status !== "GREEN" && kpi.status !== "UNKNOWN" && (
              <StatusIcon status={kpi.status} size={14} label={HEALTH[kpi.status]} />
            )}
          </p>
          <div className="flex items-end justify-between gap-2">
            <Delta kpi={kpi} currency={piece.currency} />
            <Spark series={kpi.trend} width={60} height={22} />
          </div>
        </li>
      ))}
    </ul>
  );
}

export function HealthView({ piece, isPortfolio }: { piece: HealthBlock; isPortfolio: boolean }) {
  const [row] = piece.rows;
  if (!row) return <p className="text-ink-2">No hay proyectos que enseñar.</p>;
  return isPortfolio || piece.rows.length > 1 ? <HealthTable rows={piece.rows} /> : <HealthList row={row} />;
}

const isFine = (cell: HealthRow["dimensions"][number]) => cell.status === "GREEN";

/** Un solo proyecto: lo que va mal y por qué, y el resto en una línea. */
function HealthList({ row }: { row: HealthRow }) {
  const problems = row.dimensions
    .filter((cell) => !isFine(cell) && cell.status !== "UNKNOWN")
    .sort((a, b) => HEALTH_ORDER.indexOf(a.status) - HEALTH_ORDER.indexOf(b.status));
  const rest = (["GREEN", "UNKNOWN"] as const).flatMap((status) => {
    const names = row.dimensions
      .filter((cell) => cell.status === status)
      .map((cell) => DIMENSION[cell.dimension]);
    return names.length ? [{ status, text: listed(names) }] : [];
  });
  return (
    <ul className="border-line border-t">
      <Cause status={row.overall} name="Estado general" text={HEALTH[row.overall]} />
      {problems.map((cell) => (
        <Cause
          key={cell.dimension}
          status={cell.status}
          name={DIMENSION[cell.dimension]}
          text={cell.reason ?? HEALTH[cell.status]}
        />
      ))}
      {rest.map(({ status, text }) => (
        <Cause key={status} status={status} name={HEALTH[status]} text={text} />
      ))}
    </ul>
  );
}

function Cause({ status, name, text }: { status: HealthRow["overall"]; name: string; text: string }) {
  return (
    <li className="grid grid-cols-[auto_8.5rem_minmax(0,1fr)] items-baseline gap-x-2.5 border-line border-b py-2">
      <span className="translate-y-0.5">
        <StatusIcon status={status} size={15} label={HEALTH[status]} />
      </span>
      <span className="font-[560]">{name}</span>
      <span className="text-ink-2">{text}</span>
    </li>
  );
}

function HealthTable({ rows }: { rows: readonly HealthRow[] }) {
  const dimensions = rows[0]?.dimensions.map((cell) => cell.dimension) ?? [];
  const columns: Column<HealthRow>[] = [
    {
      key: "name",
      label: "Proyecto",
      sort: (row) => row.name,
      cell: (row) => <span className="font-[560]">{row.name}</span>,
    },
    {
      key: "overall",
      label: "General",
      sort: (row) => HEALTH_ORDER.indexOf(row.overall),
      cell: (row) => <Health status={row.overall} />,
    },
    ...dimensions.map(
      (dimension): Column<HealthRow> => ({
        key: dimension,
        label: DIMENSION[dimension],
        cell: (row) => {
          const cell = row.dimensions.find((one) => one.dimension === dimension);
          return cell ? <StatusIcon status={cell.status} label={HEALTH[cell.status]} /> : null;
        },
      }),
    ),
  ];
  return (
    <DataTable
      label="Salud de cada proyecto"
      rows={rows}
      columns={columns}
      rowKey={(row) => row.project_id}
      initial={{ key: "overall", down: false }}
    />
  );
}

// ── Gráficos ─────────────────────────────────────────────────────────────

const LISTS = new Set(["table", "list"]);

/** Una tabla no cabe en media página: va siempre a todo el ancho. */
export const canBeHalf = (piece: ChartBlock) => !LISTS.has(piece.data.type);
export const isHalf = (piece: ChartBlock) => piece.width === "half" && canBeHalf(piece);

export function ChartView({
  piece,
  menu,
  project_id,
}: {
  piece: ChartBlock;
  menu: ReactNode;
  project_id: string | undefined;
}) {
  const { spec } = piece.recipe;
  return (
    <ChartFigure
      data={piece.data}
      title={piece.title ?? piece.data.title}
      menu={menu}
      project_id={project_id}
      source={spec ? { spec, project_ids: project_id ? [project_id] : [] } : undefined}
      // Los de la galería se conocen por su nombre, aunque en el informe se llamen de otra manera.
      asks={spec ? undefined : `Explícame el gráfico «${piece.data.title}».`}
    />
  );
}

/** Un bloque añadido más tarde lleva datos más recientes que el resto: se dice. */
export function Later({ as_of, report }: { as_of: string; report: string }) {
  if (as_of === report) return null;
  return <p className="mt-1 text-ink-2 text-sm">Con datos del {longDate(as_of)}.</p>;
}
