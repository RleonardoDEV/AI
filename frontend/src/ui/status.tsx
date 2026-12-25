import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import type { ClaimType, HealthStatus, KpiOut, Level, TaskStatus } from "@/api/schema";
import { cx } from "@/lib/cx";
import { change, initials } from "@/lib/format";
import { CLAIM, HEALTH, IMPACT, LEVEL, TASK_STATUS } from "@/lib/labels";
import { Arrow, StatusIcon } from "./icons";
import { Tip } from "./tip";

export function Health({
  status,
  size = 16,
  className,
}: {
  status: HealthStatus;
  size?: number;
  className?: string;
}) {
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap", className)}>
      <StatusIcon status={status} size={size} />
      {HEALTH[status]}
    </span>
  );
}

const TASK_TONE: Record<TaskStatus, string> = {
  NOT_STARTED: "border-field",
  IN_PROGRESS: "border-(--s1) bg-[linear-gradient(90deg,var(--s1)_50%,transparent_50%)]",
  BLOCKED: "border-critical bg-critical",
  DONE: "border-good bg-good",
  CANCELLED: "border-muted bg-muted",
};

/** Círculo vacío, a medias o lleno; el bloqueado lleva una barra, como una señal de prohibido. */
export function TaskDot({ status }: { status: TaskStatus }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "inline-grid size-3.5 shrink-0 place-items-center rounded-full border-2 forced-color-adjust-none",
        TASK_TONE[status],
      )}
    >
      {status === "BLOCKED" && <i className="h-0.5 w-1.5 bg-[#fff]" />}
      {status === "DONE" && (
        <svg width="8" height="8" viewBox="0 0 8 8" fill="none" stroke="#fff" strokeWidth="1.7">
          <title>Hecho</title>
          <path d="m1.5 4.2 1.7 1.7 3.3-3.7" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      )}
    </span>
  );
}

export function TaskState({ status }: { status: TaskStatus }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <TaskDot status={status} />
      {TASK_STATUS[status]}
    </span>
  );
}

/** Tres barras: el nivel se lee por cuántas están llenas. */
export function LevelMark({ level, impact }: { level: Level | null; impact?: boolean }) {
  if (!level) return <span className="text-ink-2">—</span>;
  const count = { LOW: 1, MEDIUM: 2, HIGH: 3 }[level];
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
        {[0, 1, 2].map((index) => (
          <rect
            key={index}
            x={index * 4.25}
            y={8 - index * 4}
            width="3"
            height={4 + index * 4}
            rx="1"
            fill={index < count ? "var(--ink)" : "var(--line-2)"}
          />
        ))}
      </svg>
      {(impact ? IMPACT : LEVEL)[level]}
    </span>
  );
}

const TAG = {
  plain: "bg-sunken",
  accent: "bg-accent-soft",
  good: "bg-good-soft",
  warning: "bg-warning-soft",
  serious: "bg-serious-soft",
  critical: "bg-critical-soft",
  outline: "border border-line-2",
};

export function Tag({
  children,
  tone = "plain",
  icon: Icon,
}: {
  children: ReactNode;
  tone?: keyof typeof TAG;
  icon?: LucideIcon;
}) {
  return (
    <span
      className={cx(
        "inline-flex max-w-full items-center gap-1 whitespace-nowrap rounded-sm px-1.5 py-px text-sm",
        TAG[tone],
      )}
    >
      {Icon && <Icon size={13} strokeWidth={1.9} aria-hidden="true" className="shrink-0" />}
      <span className="truncate">{children}</span>
    </span>
  );
}

const CLAIM_HELP: Record<ClaimType, string> = {
  FACT: "Sale directamente de los datos del proyecto.",
  PREDICTION: "Es una previsión calculada, no un hecho.",
  INFERENCE: "Es una conclusión sacada de los datos.",
  RECOMMENDATION: "Es una recomendación: la decisión es tuya.",
};

/** De qué clase es una afirmación. Un dato no lleva distintivo: es lo normal. */
export function Claim({ type }: { type: ClaimType }) {
  if (type === "FACT") return null;
  return (
    <Tip text={CLAIM_HELP[type]}>
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: se llega con el teclado para leer la aclaración */}
      <span tabIndex={0} className="cursor-help rounded-sm border border-line-2 px-1 text-ink-2 text-xs">
        {CLAIM[type]}
      </span>
    </Tip>
  );
}

const HUES = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"];

function hueOf(name: string): string {
  let sum = 0;
  for (const letter of name) sum = (sum * 31 + letter.charCodeAt(0)) >>> 0;
  return HUES[sum % HUES.length] ?? "--s1";
}

export function Avatar({ name, size = 24 }: { name: string; size?: number }) {
  return (
    <span
      aria-hidden="true"
      className="inline-grid shrink-0 place-items-center rounded-full font-[620] text-ink"
      style={{
        inlineSize: size,
        blockSize: size,
        fontSize: size * 0.4,
        background: `color-mix(in oklab, var(${hueOf(name)}) 26%, var(--surface))`,
      }}
    >
      {initials(name)}
    </span>
  );
}

export function Person({ name, size = 22 }: { name: string | null | undefined; size?: number }) {
  if (!name) return <span className="text-ink-2">Sin asignar</span>;
  return (
    <span className="inline-flex min-w-0 max-w-full items-center gap-2">
      <Avatar name={name} size={size} />
      <span className="truncate">{name}</span>
    </span>
  );
}

/** Avance con la marca de por dónde debería ir. */
export function Progress({
  value,
  expected,
  label,
  tone = "accent",
}: {
  value: number | null | undefined;
  expected?: number | null | undefined;
  label: string;
  tone?: string;
}) {
  const clamp = (number: number) => Math.max(0, Math.min(100, number));
  return (
    <span
      role="img"
      aria-label={label}
      className="relative block h-1.5 min-w-12 rounded-full bg-line forced-color-adjust-none"
    >
      {value !== null && value !== undefined && value > 0 && (
        <i
          className="absolute inset-y-0 start-0 rounded-full"
          style={{ inlineSize: `${clamp(value)}%`, background: `var(--${tone})` }}
        />
      )}
      {expected !== null && expected !== undefined && (
        <i
          className="-inset-y-[3px] absolute w-0.5 bg-ink"
          style={{ insetInlineStart: `calc(${clamp(expected)}% - 1px)` }}
        />
      )}
    </span>
  );
}

/** Variación frente a la semana anterior, con flecha y si es para bien o para mal. */
export function Delta({
  kpi,
  currency,
}: {
  kpi: Pick<KpiOut, "delta" | "unit" | "is_improving">;
  currency?: string | undefined;
}) {
  if (kpi.delta === null || kpi.delta === undefined) return null;
  const text = change(kpi.delta, kpi.unit, currency);
  // Una variación que se queda en cero al redondear no ha ido a ninguna parte.
  if (!/[1-9]/.test(text)) return <span className="text-ink-2 text-sm">sin cambios</span>;
  const tone =
    kpi.is_improving === null ? "var(--ink-2)" : kpi.is_improving ? "var(--good)" : "var(--critical)";
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-ink-2 text-sm">
      <Arrow up={kpi.delta > 0} tone={tone} />
      {text}
      {kpi.is_improving !== null && (
        <span className="sr-only">
          {kpi.is_improving ? ", a mejor" : ", a peor"} respecto a la semana anterior
        </span>
      )}
    </span>
  );
}
