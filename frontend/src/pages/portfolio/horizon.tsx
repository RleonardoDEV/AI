import { Link } from "react-router";
import type { ProjectSummaryOut } from "@/api/schema";
import { cx } from "@/lib/cx";
import { addMonths, startOfMonth, toDay } from "@/lib/dates";
import { chance, dayMonth, monthName, nearDate, plural, shortDate } from "@/lib/format";
import { HEALTH } from "@/lib/labels";
import { StatusIcon } from "@/ui/icons";

const PAST_DAYS = 75;

interface Scale {
  at: (iso: string) => number;
  months: { at: number; label: string; isYear: boolean }[];
}

/** Un trozo del pasado y todo el futuro: lo que importa es lo que queda. */
export function timeScale(projects: readonly ProjectSummaryOut[], today: string): Scale {
  const starts = projects.map((item) => item.start_date).filter((date) => date !== null);
  const ends = projects
    .flatMap((item) => [item.target_end, item.projected_finish, item.finish_p80])
    .filter((date) => date !== null);
  const now = toDay(today);
  const first = Math.max(Math.min(now - 14, ...starts.map(toDay)), now - PAST_DAYS);
  const last = Math.max(now + 45, ...ends.map(toDay));
  // Aire a la derecha para que quepa la fecha que va detrás de la última previsión.
  const end = last + (last - first) * 0.15;
  const at = (iso: string) => ((toDay(iso) - first) / (end - first)) * 100;

  const months: Scale["months"] = [];
  const step = Math.max(1, Math.ceil((end - first) / 30.4 / 9));
  for (let month = addMonths(startOfMonth(today), -3); at(month) < 100; month = addMonths(month, 1)) {
    if (at(month) < 0 || (Number(month.slice(5, 7)) - 1) % step) continue;
    const isYear = month.slice(5, 7) === "01";
    months.push({ at: at(month), label: isYear ? month.slice(0, 4) : monthName(month).slice(0, 3), isYear });
  }
  return { at, months };
}

/** Color del tramo previsto: según caiga antes, a caballo o después de lo comprometido. */
export function outlookTone(project: ProjectSummaryOut): string {
  const { target_end, projected_finish, finish_p80 } = project;
  if (!target_end || !projected_finish) return "var(--ink-2)";
  if (projected_finish > target_end) return "var(--critical)";
  return finish_p80 && finish_p80 > target_end ? "var(--warning)" : "var(--good)";
}

/**
 * El horizonte: lo que se ha comprometido frente a lo que se ve venir, en una sola línea de
 * tiempo para toda la cartera.
 */
export function Horizon({ projects, today }: { projects: readonly ProjectSummaryOut[]; today: string }) {
  const scale = timeScale(projects, today);
  const now = scale.at(today);
  return (
    <div className="@container">
      <div className="relative [--figures:0rem] [--name:0rem] @3xl:[--figures:12.5rem] @3xl:[--name:17rem]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 start-(--name) end-(--figures) overflow-clip"
        >
          {scale.months.map((month) => (
            <i
              key={month.at}
              className={cx("absolute inset-y-0 border-s", month.isYear ? "border-line-2" : "border-line")}
              style={{ insetInlineStart: `${month.at}%` }}
            >
              {/* Al que asoma por el final no le cabe el nombre. */}
              {month.at < 94 && (
                <span className="absolute start-1.5 top-0.5 whitespace-nowrap text-ink-2 text-xs not-italic">
                  {month.label}
                </span>
              )}
            </i>
          ))}
        </div>
        {/* Detrás de las filas, para no cruzar los nombres en una pantalla estrecha, y en su propio
            renglón: junto a los meses taparía el que toque. */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 start-(--name) end-(--figures)"
        >
          <i className="absolute top-5 bottom-0 w-px bg-accent" style={{ insetInlineStart: `${now}%` }}>
            <span className="-translate-x-1/2 absolute top-0 whitespace-nowrap rounded-sm bg-accent px-1.5 font-[600] text-on-accent text-xs not-italic">
              Hoy
            </span>
          </i>
        </div>
        <ol className="relative pt-11">
          {projects.map((project) => (
            <Row key={project.id} project={project} scale={scale} today={today} />
          ))}
        </ol>
      </div>
      <Legend />
    </div>
  );
}

function Row({ project, scale, today }: { project: ProjectSummaryOut; scale: Scale; today: string }) {
  const { start_date, target_end, projected_finish, finish_p80, progress_pct, slip_days } = project;
  const tone = outlookTone(project);
  const clamp = (value: number) => Math.max(0, Math.min(100, value));
  const from = clamp(scale.at(start_date ?? today));
  const to = clamp(scale.at(target_end ?? projected_finish ?? today));
  const far = finish_p80 ?? projected_finish;
  // El avance se pinta sobre el plan entero, aunque su principio quede fuera de la vista.
  const begin = scale.at(start_date ?? today);
  const done = clamp(begin + ((to - begin) * (progress_pct ?? 0)) / 100);
  return (
    <li className="group relative border-line border-b hover:bg-hover has-focus-visible:bg-hover">
      <Link
        to={`/projects/${project.id}`}
        className="grid outline-offset-[-2px] @3xl:grid-cols-[var(--name)_minmax(0,1fr)_var(--figures)] @3xl:items-center"
      >
        <span className="flex min-w-0 items-start gap-2.5 bg-surface pt-2.5 @3xl:bg-transparent @3xl:py-2.5 @3xl:pe-5">
          <span className="mt-0.5">
            <StatusIcon status={project.health} label={HEALTH[project.health]} />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate font-[600]">{project.name}</span>
            <span className="block truncate text-ink-2 text-sm">
              {project.headline ??
                (project.health === "UNKNOWN" ? "Faltan datos para valorarlo" : "Todo en orden")}
            </span>
          </span>
          <span className="whitespace-nowrap text-end @3xl:hidden">
            <Outcome project={project} today={today} />
          </span>
        </span>
        <span aria-hidden="true" className="relative block h-13 @3xl:h-15">
          <i
            className={cx(
              "absolute top-[62%] h-2 bg-line-2/55",
              from > 0 ? "rounded-full" : "rounded-e-full",
            )}
            style={{ insetInlineStart: `${from}%`, inlineSize: `${Math.max(0, to - from)}%` }}
          />
          <i
            className={cx("absolute top-[62%] h-2 bg-accent", from > 0 ? "rounded-full" : "rounded-e-full")}
            style={{ insetInlineStart: `${from}%`, inlineSize: `${Math.max(0, done - from)}%` }}
          />
          {projected_finish && far && (
            <>
              <i
                className="absolute top-[62%] mt-[3px] h-0.5"
                style={{
                  insetInlineStart: `${scale.at(projected_finish)}%`,
                  inlineSize: `${scale.at(far) - scale.at(projected_finish)}%`,
                  background: tone,
                }}
              />
              <i
                className="absolute top-[62%] -mt-0.5 h-3 w-0.5 rounded-full"
                style={{ insetInlineStart: `calc(${scale.at(far)}% - 1px)`, background: tone }}
              />
              <i
                className="absolute top-[62%] -mt-0.5 size-3 rounded-full ring-2 ring-surface"
                style={{ insetInlineStart: `calc(${scale.at(projected_finish)}% - 6px)`, background: tone }}
              />
              {/* Si llega antes de lo comprometido basta con una fecha: dos juntas se confunden. */}
              {(!target_end || far > target_end) && (
                <span
                  className="absolute top-[62%] -mt-1 whitespace-nowrap ps-2 text-xs"
                  style={{ insetInlineStart: `${scale.at(far)}%` }}
                >
                  {dayMonth(far)}
                </span>
              )}
            </>
          )}
          {target_end && (
            <i
              className="absolute top-[24%] bottom-[14%] w-0.5 bg-ink"
              style={{ insetInlineStart: `${to}%` }}
            >
              <svg width="9" height="9" viewBox="0 0 9 9" className="absolute start-0.5 top-0">
                <title>Fecha comprometida</title>
                <path d="M0 0 9 3.6 0 7.2Z" fill="var(--ink)" />
              </svg>
              <span className="absolute end-1.5 top-[-3px] whitespace-nowrap text-ink-2 text-xs not-italic">
                {dayMonth(target_end)}
              </span>
            </i>
          )}
        </span>
        <span className="hidden justify-self-end pe-1 text-end @3xl:block">
          <Outcome project={project} today={today} />
        </span>
        <span className="sr-only">
          {target_end && `Comprometido el ${shortDate(target_end)}.`}
          {projected_finish && ` Previsto el ${shortDate(projected_finish)}`}
          {far && `, y antes del ${shortDate(far)} en 8 de cada 10 casos.`}
          {slip_days !== null && slip_days > 0 && ` Va ${plural(slip_days, "día")} tarde.`}
        </span>
      </Link>
    </li>
  );
}

function Outcome({ project, today }: { project: ProjectSummaryOut; today: string }) {
  const [main, note] = outcomeOf(project, today);
  return (
    <>
      <span className="block font-[600]">{main}</span>
      <span className="block text-ink-2 text-sm">{note}</span>
    </>
  );
}

/** Cómo va respecto a lo prometido; si no se ha prometido nada, cuándo acabaría. */
export function outcomeOf(
  {
    slip_days,
    delay_probability,
    projected_finish,
    target_end,
    progress_pct,
    tasks_undated,
  }: ProjectSummaryOut,
  today: string,
): [main: string, note: string | null] {
  if (slip_days === null) {
    if (progress_pct === 100) return ["Todo terminado", null];
    if (!projected_finish || target_end) {
      return ["Sin previsión", tasks_undated ? "Faltan fechas en el plan" : null];
    }
    return [`Hacia el ${nearDate(projected_finish, today)}`, "Sin fecha comprometida"];
  }
  const main =
    slip_days > 0
      ? `${plural(slip_days, "día")} tarde`
      : slip_days < 0
        ? `${plural(-slip_days, "día")} de margen`
        : "Justo a tiempo";
  return [main, delay_probability === null ? null : `Prob. de retraso ${chance(delay_probability)}`];
}

function Legend() {
  const item = "inline-flex items-center gap-2";
  return (
    <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-1.5 text-ink-2 text-sm">
      <li className={item}>
        <span aria-hidden="true" className="relative h-2 w-9 overflow-clip rounded-full bg-line-2/55">
          <i className="absolute inset-y-0 start-0 w-5 rounded-full bg-accent" />
        </span>
        Plan y lo avanzado
      </li>
      <li className={item}>
        <svg width="12" height="15" viewBox="0 0 12 15" aria-hidden="true">
          <path d="M1 0v15" stroke="var(--ink)" strokeWidth="2" />
          <path d="M2 0 11 3.6 2 7.2Z" fill="var(--ink)" />
        </svg>
        Fecha comprometida
      </li>
      <li className={item}>
        <svg width="36" height="12" viewBox="0 0 36 12" aria-hidden="true">
          <path d="M6 6h28M34 0v12" stroke="var(--ink-2)" strokeWidth="2" />
          <circle cx="6" cy="6" r="6" fill="var(--ink-2)" />
        </svg>
        Fecha prevista, y hasta cuándo en 8 de cada 10 casos
      </li>
    </ul>
  );
}
