// Cómo se ve cada bloque de un informe: igual que al exportarlo, y escribible en su sitio.
import { ArrowRight, X } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router";
import type { ChartBlock, HealthBlock, HealthRow, KpisBlock } from "@/api/schema";
import { ChartFigure } from "@/charts/figure";
import { Spark } from "@/charts/spark";
import { cx } from "@/lib/cx";
import { listed, longDate } from "@/lib/format";
import { DIMENSION, HEALTH, HEALTH_ORDER } from "@/lib/labels";
import { IconButton } from "@/ui/button";
import { StatusIcon } from "@/ui/icons";
import { kpiText } from "@/ui/kpi";
import { Claim, Delta, Health, Tag } from "@/ui/status";
import { type Column, DataTable } from "@/ui/table";
import { Tip } from "@/ui/tip";
import type { Facts, Line } from "./draft";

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
        if (!value.trim()) onEmpty();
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

/** La primera frase es la idea; las demás, una lista. Lo que no es un hecho lo dice. */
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
  const [first, ...rest] = lines as [Line, ...Line[]];
  const write = (line: Line, index: number, className?: string) =>
    tools ? (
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
        <Marks line={line} />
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
    ) : (
      <span className={cx("min-w-0 max-w-prose text-pretty", className)}>
        {line.text} <Marks line={line} />
      </span>
    );
  return (
    <div className="grid gap-2">
      <div className="flex">{write(first, 0, isLead ? "text-md leading-6" : "")}</div>
      {rest.length > 0 && (
        <ul className="grid gap-1.5">
          {rest.map((line, index) => (
            <li key={line.key} className="flex items-start gap-2.5">
              <Bullet isStep={line.claim_type === "RECOMMENDATION"} isWritten={Boolean(tools)} />
              {write(line, index + 1)}
            </li>
          ))}
        </ul>
      )}
      <Sources lines={lines} piece={piece} />
    </div>
  );
}

function Bullet({ isStep, isWritten }: { isStep: boolean; isWritten: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cx("grid h-5 w-3.5 shrink-0 place-items-center text-ink-2", isWritten && "mt-0.5")}
    >
      {isStep ? <ArrowRight size={14} strokeWidth={1.9} /> : <i className="size-1 rounded-full bg-ink-2" />}
    </span>
  );
}

function Marks({ line }: { line: Line }) {
  const unverified = line.unverified ?? [];
  if (line.claim_type === "FACT" && !unverified.length && !line.edited) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 align-baseline">
      <Claim type={line.claim_type} />
      {unverified.length > 0 && (
        <Tip text="Esta cifra no aparece en las fuentes de la frase. Compruébala antes de enviar el informe.">
          {/* biome-ignore lint/a11y/noNoninteractiveTabindex: se llega con el teclado para leer la aclaración */}
          <span tabIndex={0} className="cursor-help rounded-sm">
            <Tag tone="warning">Sin contrastar: {unverified.join(", ")}</Tag>
          </span>
        </Tip>
      )}
      {line.edited && !unverified.length && <span className="text-ink-2 text-xs">Retocada</span>}
    </span>
  );
}

/** De dónde sale lo que dice un apartado, con un enlace a cada sitio. */
function Sources({ piece, lines }: { piece: Facts; lines: readonly Line[] }) {
  const cited = new Set(lines.flatMap((line) => line.evidence_ids ?? []));
  const sources = new Map(
    (piece.evidence ?? [])
      .filter((item) => cited.has(item.evidence_id))
      .map((item) => [item.citation, item.link]),
  );
  if (!sources.size) return null;
  return (
    <details className="text-ink-2 text-sm print:hidden">
      <summary className="w-fit rounded-sm hover:text-ink">
        {sources.size === 1 ? "Fuente" : `Fuentes (${sources.size})`}
      </summary>
      <ul className="mt-1 grid gap-0.5 ps-4">
        {[...sources].map(([citation, link]) => (
          <li key={citation}>
            {link?.startsWith("/") ? (
              <Link to={link} className="underline decoration-line-2 underline-offset-3 hover:text-ink">
                {citation}
              </Link>
            ) : (
              citation
            )}
          </li>
        ))}
      </ul>
    </details>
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
  return (
    <ChartFigure
      data={piece.data}
      title={piece.title ?? piece.data.title}
      menu={menu}
      project_id={project_id}
      className={canBeHalf(piece) ? "[&_svg[data-plot]]:min-h-56" : ""}
    />
  );
}

/** Un bloque añadido más tarde lleva datos más recientes que el resto: se dice. */
export function Later({ as_of, report }: { as_of: string; report: string }) {
  if (as_of === report) return null;
  return <p className="mt-1 text-ink-2 text-sm">Con datos del {longDate(as_of)}.</p>;
}
